"""Measure overhead on the four previously working apps, using both real binaries in one session."""
import argparse
from contextlib import contextmanager
import gzip
from pathlib import Path
import secrets
import signal
from statistics import median
import subprocess
import sys

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import machines  # noqa: E402
import client  # noqa: E402
from audit import assess, read, verify_memory  # noqa: E402
from cases import fixture  # noqa: E402
from checks.scroll import case_ids  # noqa: E402
from inputs import ROOT, encode, runtime_assets, sha  # noqa: E402
from machines import (FLESH_SHA, FLESH_SOURCE, OUTPUT, PRE_SCROLL_BINARY, PRE_SCROLL_SOURCE, browser,  # noqa: E402
                      file_sha, require, strict_json, thermal, versions)
from matrix import ORDERS, visits  # noqa: E402
from run import now, stopped, workflow  # noqa: E402
from server import page, serve  # noqa: E402

BUILDS = {"before": (ROOT / "build/flesh/grouped-pre-nested", PRE_SCROLL_BINARY, PRE_SCROLL_SOURCE),
          "after": (OUTPUT, FLESH_SHA, FLESH_SOURCE)}


def schedule():
    for block in range(len(ORDERS)):
        for label in (("before", "after") if block % 2 == 0 else ("after", "before")):
            yield block, label


@contextmanager
def select(label):
    path, digest, source = BUILDS[label]
    require(path.resolve() == path and file_sha(path) == digest, "Wrong executable")
    version = subprocess.check_output([path, "--version"], text=True, timeout=6).strip()
    require(version.endswith(f" {source} grouped"), "Wrong build")
    # Select the same absolute path for the launcher and the process-tree
    # sampler. This diagnostic runs sequentially in its own Python process.
    require(client.OUTPUT == machines.OUTPUT == OUTPUT, "Another selection is active")
    try:
        client.OUTPUT = machines.OUTPUT = path
        yield digest
    finally:
        client.OUTPUT = machines.OUTPUT = OUTPUT
        require(file_sha(path) == digest, "Executable changed during run")


def record(path, control):
    require(path.name.endswith(".json.gz") and not path.exists() and not path.is_symlink(), "Use a fresh path")
    env = versions()
    require(env == control["environment"], "Changed environment")
    signal.signal(signal.SIGTERM, stopped)
    runtimes = runtime_assets()
    report = dict(id=secrets.token_hex(8), control=control["id"], environment=env, code=file_sha(Path(__file__)),
                  runs=[], complete=False, started=now())
    print("Session", report["id"], flush=True)
    with path.open("xb") as stream:
        try:
            with serve(runtimes) as site:
                report["assets"] = site.manifest()
                require(report["assets"] == control["assets"], "Different application bytes")
                for block, label in schedule():
                    with select(label) as digest, browser("flesh", site.origin, report["id"], None) as (rpc, launch):
                        launch.update(block=block, label=label, sha=digest, visits=[])
                        report["runs"].append(launch)
                        launch["warm"] = workflow(site, "flesh", rpc, "address", 100 + block)
                        require(assess(launch["warm"]) == "pass", "Failed warmup")
                        for app, seed, lag in visits(block):
                            if app != "stock":
                                launch["visits"].append(workflow(site, "flesh", rpc, app, seed, lag))
                    print(block, label, len(launch["visits"]), flush=True)
            require(site.errors == 0, "Server error")
            report.update(health=thermal(), issued=len(site.cases), complete=True, ended=now())
        finally:
            stream.write(gzip.compress(encode(report), mtime=0))


def verify(report, control):
    require(report["complete"] and report["id"] != control["id"] == report["control"]
            and report["code"] == file_sha(Path(__file__)) and report["assets"] == control["assets"]
            and report["environment"] == control["environment"] and report["health"]["pressure"] == 1,
            "Wrong recording or inputs")
    seen = case_ids(control)
    pairs = {}
    for launch, (block, label) in zip(report["runs"], schedule(), strict=True):
        require((launch["driver"], launch["block"], launch["label"], launch["sha"]) ==
                ("flesh", block, label, BUILDS[label][1]) and launch["health"]["pressure"] == 1, "Wrong launch")
        rows = [launch["warm"], *launch["visits"]]
        jobs = [("address", 100 + block, 0), *(job for job in visits(block) if job[0] != "stock")]
        for row, (app, seed, lag) in zip(rows, jobs, strict=True):
            require(row["case"] not in seen and len(bytes.fromhex(row["case"])) == 16, "Repeated ledger")
            seen.add(row["case"])
            require((row["driver"], row["app"], row["seed"], row["lag"], row["fault"]) ==
                    ("flesh", app, seed, lag, ""), "Wrong visit")
            require(row["document"] == sha(page(app, fixture(app, seed)[1])) and assess(row) == "pass"
                    and 0 < row["openMs"] < row["totalMs"] < 35000, "Bad visit")
            verify_memory(row)
            if app != "address":
                pairs.setdefault((app, seed, lag), {})[label] = row["totalMs"]
    require(len(seen) - control["issued"] == report["issued"] == 204 and len(pairs) == 96
            and all(p.keys() == BUILDS.keys() for p in pairs.values()), "Incomplete pairing")
    return pairs


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("control", type=Path)
    cli.add_argument("file", type=Path)
    cli.add_argument("--record", action="store_true")
    args = cli.parse_args()
    control = read(args.control)
    if args.record:
        record(args.file, control)
    with gzip.open(args.file, "rt", encoding="utf-8") as f:
        pairs = verify(strict_json(f.read()), control)
    for lag in (0, 40, None):
        group = [pair for key, pair in pairs.items() if lag is None or lag == key[2]]
        old, new = [[p[k] for p in group] for k in ("before", "after")]
        delta = [y - x for x, y in zip(old, new, strict=True)]
        print(lag, len(group), "pairs. Median ms before / after", round(median(old), 3), round(median(new), 3),
              "median paired change ms", round(median(delta), 3),
              "summed time change %", round(100 * (sum(new) / sum(old) - 1), 3))
