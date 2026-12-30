"""How much of a known-workflow speedup survives launching and changing drivers?"""
import argparse
import gzip
from itertools import groupby
from pathlib import Path
import secrets
import signal
from statistics import median
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from audit import assess, memory, read, verify_memory  # noqa: E402
from cases import APPS, VIEWPORT, fixture  # noqa: E402
from inputs import encode, runtime_assets, sha  # noqa: E402
from machines import (BROWSER, PW, elapsed, file_sha, instance, node_instance, require, strict_json,
                      thermal, versions)  # noqa: E402
from run import now, stopped, workflow  # noqa: E402
from server import page, serve  # noqa: E402

POLICIES = ("playwright", "cdp", "in-order", "grouped")
# Each policy occupies every position once. Every directed adjacency occurs once.
ORDERS = ((0, 1, 3, 2), (1, 2, 0, 3), (2, 3, 1, 0), (3, 0, 2, 1))


def schedule(block, policy):
    jobs = []
    for turn in range(2):
        for app in APPS:
            lag = ((block + turn) % 2) * 40
            driver = policy if policy in POLICIES[:2] else ("playwright" if app == "stock" else "flesh")
            jobs.append((driver, app, 601 + block, lag))
    if policy == "grouped":
        jobs.sort(key=lambda job: job[0] != "flesh")
    for driver, group in groupby(jobs, key=lambda job: job[0]):
        yield driver, list(group)


def measure(report, site, scratch, block, policy):
    trial = dict(block=block, policy=policy, health=thermal(), segments=[])
    report["trials"].append(trial)
    # The timer includes scheduling, every process start/stop, browser work, server audit and memory sampling.
    begin = time.perf_counter_ns()
    for driver, group in schedule(block, policy):
        part = dict(driver=driver, rows=[])
        trial["segments"].append(part)
        if driver == "flesh":
            manager = instance(site.origin, "apps-" + report["id"], "x".join(map(str, VIEWPORT)))
        else:
            manager = node_instance(driver, site.origin, scratch)
        with manager as (client, start):
            if driver == "flesh":
                client.initialize()
            else:
                info, _ = client.request("initialize")
                require(info["browser"] == BROWSER and info["mode"] == driver and
                        info.get("playwright") == (PW if driver == "playwright" else None), "Wrong driver")
            part["readyMs"] = elapsed(start)
            for _, app, seed, lag in group:
                row = workflow(site, driver, client, app, seed, lag)
                part["rows"].append(row)
                require(assess(row) == "pass", "Stop on first discrepancy. Do not retry.")
            closing = time.perf_counter_ns()
        part["closeMs"] = elapsed(closing)
    trial["wallMs"] = elapsed(begin)
    print("Block", block + 1, policy, len(trial["segments"]), "starts,", trial["wallMs"], "ms", flush=True)


def verify(report, control):
    require(report["complete"] is True and report["runner"] == file_sha(Path(__file__)), "Partial or changed run")
    require(report["environment"] == control["environment"] and report["baseline"] == control["id"]
            and report["id"] != control["id"], "Bad comparison inputs")
    require(report["assets"] == control["assets"], "New app resources")
    ids = set()
    order = [(block, POLICIES[i]) for block, sequence in enumerate(ORDERS) for i in sequence]
    for trial, (block, policy) in zip(report["trials"], order, strict=True):
        require((trial["block"], trial["policy"]) == (block, policy) and trial["health"]["pressure"] == 1,
                "Unexpected trial")
        floor = 0
        for segment, (driver, jobs) in zip(trial["segments"], schedule(block, policy), strict=True):
            require(segment["driver"] == driver and segment["readyMs"] > 0 and segment["closeMs"] > 0,
                    "Missing launch or shutdown")
            floor += segment["readyMs"] + segment["closeMs"]
            for row, job in zip(segment["rows"], jobs, strict=True):
                require((row["driver"], row["app"], row["seed"], row["lag"]) == job and not row["fault"],
                        "Unmatched work")
                require(row["case"] not in ids and len(bytes.fromhex(row["case"])) == 16, "Repeated case")
                ids.add(row["case"])
                app, seed = row["app"], row["seed"]
                require(row["document"] == sha(page(app, fixture(app, seed)[1])), "Wrong application")
                require(assess(row) == "pass" and 0 < row["openMs"] <= row["totalMs"], "Unverified workflow")
                verify_memory(row)
                floor += row["totalMs"]
        require(floor <= trial["wallMs"] + 0.02, "Omitted work from timer")
    require(len(ids) == report["issued"] == 160 and report["health"]["pressure"] == 1, "Incomplete matrix")


def summary(report):
    baseline = [r["wallMs"] for r in report["trials"] if r["policy"] == "playwright"]
    for policy in POLICIES:
        trials = [r for r in report["trials"] if r["policy"] == policy]
        walls = [t["wallMs"] for t in trials]
        costs = [sum(part["readyMs"] + part["closeMs"] for part in t["segments"]) for t in trials]
        footprints = [memory(r) for t in trials for part in t["segments"] for r in part["rows"]]
        print(policy, "ms", walls, "median, median launch+close, max sampled MiB, net % saved, wins",
              round(median(walls), 2), round(median(costs), 2), round(max(footprints), 2),
              round(100 * (1 - sum(walls) / sum(baseline)), 2),
              sum(w < b for w, b in zip(walls, baseline, strict=True)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["record", "verify"])
    parser.add_argument("baseline", type=Path)
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    control = read(args.baseline)
    if args.mode == "verify":
        report = strict_json(gzip.decompress(args.path.read_bytes()))
        verify(report, control)
        summary(report)
        return
    signal.signal(signal.SIGTERM, stopped)
    require(args.path.name.endswith(".json.gz") and not args.path.exists(), "Use an unused filename")
    env = versions()
    require(env == control["environment"], "Toolchain changed")
    assets = runtime_assets()
    key = secrets.token_hex(8)
    scratch = Path(tempfile.mkdtemp(prefix="flesh-apps-" + key + "-", dir="/private/tmp"))
    print("Scratch", scratch, flush=True)
    report = dict(id=key, baseline=control["id"], started=now(), environment=env,
                  runner=file_sha(Path(__file__)), complete=False, trials=[])
    with args.path.open("xb") as output:
        try:
            with serve(assets) as site:
                report["assets"] = site.manifest()
                require(report["assets"] == control["assets"], "Changed scripts")
                for block, sequence in enumerate(ORDERS):
                    for policy in sequence:
                        measure(report, site, scratch, block, POLICIES[policy])
            require(site.errors == 0, "Server error")
            report.update(issued=len(site.cases), ended=now(), health=thermal(), complete=True)
            verify(report, control)
        finally:
            output.write(gzip.compress(encode(report), compresslevel=6, mtime=0))
    summary(report)


if __name__ == "__main__":
    main()
