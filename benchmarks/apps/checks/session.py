"""Check the interrupted panel experiment or run just the independent one-page queue."""
import argparse
import gzip
from pathlib import Path
import secrets
import signal
from statistics import median
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "followup"))
import study  # noqa: E402
from audit import assess, memory, p95, read, verify_memory  # noqa: E402
from cases import DRIVERS, fixture  # noqa: E402
from inputs import encode, runtime_assets, sha  # noqa: E402
from machines import BROWSER, browser, file_sha, require, strict_json, thermal, versions  # noqa: E402
from run import now, stopped  # noqa: E402
from server import page, serve  # noqa: E402


def check_runs(report, control):
    require(report["environment"] == control["environment"] and report["baseline"] == control["id"],
            "Wrong control")
    require(report["sources"] == study.hashes() and report["queueScript"] == sha(study.queue_source()),
            "Changed queue implementation")
    require(report["id"] != control["id"], "Reused session")


def inspect_tickets(launch, *, partial=False):
    jobs = launch["jobs"]
    require(sha(study.queue_page(jobs)) == jobs[0]["document"], "Changed queue")
    count = 0
    for seed, row in zip(study.JOBS, jobs, strict=True):
        require(row["seed"] == seed and row["driver"] == launch["driver"] and row["app"] == "inbox"
                and row["lag"] == 0 and row["fault"] == "", "Unexpected job")
        if partial and "open" not in row:
            # The next GET may have reached the server before the opening RPC returned.
            log = row["ledger"]
            require(not log["submitted"] and not log["writes"] and not log["reads"] and "act" not in row,
                    "Unresolved write in interrupted run")
            require(log["loads"] in (0, int(seed == study.JOBS.start + count)) and not log["visits"],
                    "Unexpected load after interruption")
            continue
        require(seed == study.JOBS.start + count and study.queued_ok(row), f"Failed job {seed}")
        require(0 < row["openMs"] <= row["totalMs"] < 35000, "Invalid time")
        if count == 0:
            require(set(row["assets"]) >= {"react.js", "app.js", "app.css", "inbox.js"}, "Missing inputs")
        else:
            require(not row["assets"], "New navigation")
        verify_memory(row)
        count += 1
    return count


def check_panels(report, control):
    """Check only finished probes. Never mark the interrupted queue complete or include it in timings."""
    check_runs(report, control)
    require(report["complete"] is False, "Expected the interrupted recording")
    require([s["driver"] for s in report["panels"]] == list(DRIVERS), "Missing browser")
    ids = []
    for launch in report["panels"]:
        schedule = [(s, v) for s in study.SEEDS for v in study.VARIANTS]
        for row, (seed, variant) in zip(launch["rows"], schedule, strict=True):
            ids.append(row["case"])
            d = launch["driver"]
            require((row["seed"], row["variant"], row["app"], row["driver"]) ==
                    (seed, variant, "stock", d), "Mismatched panel")
            job = fixture("stock", seed)[1]
            require(row["document"] == sha(study.instrument(page("stock", job), variant)), "Changed panel")
            verify_memory(row)
            before, after = row["bounds"]
            require(before[0] > 760 and not before[5], "Target already visible")
            if variant == "reveal":
                require(after[3] > 0 and after[5], "Panel did not reveal the target")
            else:
                require(before == after, "Unexpected app scroll")
            if variant == "nested" and d == "flesh":
                require(assess(row) == "action failed" and row["act"]["completed"] == 2 and row["hit"] is None
                        and not row["ledger"]["submitted"] and not row["ledger"]["writes"], "Unexpected click")
            else:
                require(assess(row) == "pass" and row["hit"][0] == "edit-" + job, "Wrong panel outcome")
    for row, kind in zip(report["roles"], ("shadow", "frame"), strict=True):
        ids.append(row["case"])
        require(row["app"] == kind and row["driver"] == "flesh" and row["actual"] == ["Waiting", ""]
                and row["result"]["completed"] == 2 and not row["result"]["ok"], "Unexpected role action")
    picker = report["picker"]
    ids.append(picker["case"])
    require(picker["result"] == dict(browser=BROWSER, values=["Chosen"], text="Chosen"), "Picker mismatch")
    require(len(report["queues"]) == 1 and report["queues"][0]["driver"] == "cdp", "Unexpected partial queue")
    interrupted = report["queues"][0]
    count = inspect_tickets(interrupted, partial=True)
    ids.extend(row["case"] for row in interrupted["jobs"])
    require(len(ids) == len(set(ids)) and count < len(study.JOBS), "Bad interruption boundary")
    print("27 panel visits, two role checks and one native select verified.",
          count, "verified tickets in the interrupted queue excluded from comparisons.")


def validate(report, control):
    check_runs(report, control)
    require(report["complete"] and report["runner"] == file_sha(Path(__file__)), "Incomplete or changed session")
    require([s["driver"] for s in report["queues"]] == list(DRIVERS), "Unmatched driver order")
    ids = set()
    for launch in report["queues"]:
        require(launch["health"]["pressure"] == 1 and len(launch["healthChecks"]) == 3
                and all(h["pressure"] == 1 for h in launch["healthChecks"]), "Health guard")
        require(inspect_tickets(launch) == len(study.JOBS), "Incomplete queue")
        ids.update(row["case"] for row in launch["jobs"])
    require(len(ids) == report["issued"] == 3 * len(study.JOBS), "Wrong backend count")
    for launch in report["queues"]:
        rows = launch["jobs"]
        times = [r["totalMs"] for r in rows[1:]]
        print(launch["driver"], len(rows), "verified, 99 transitions p50/p95 ms, physical MiB first/last ten, max",
              [round(v, 2) for v in (median(times), p95(times), median(map(memory, rows[:10])),
                                     median(map(memory, rows[-10:])), max(map(memory, rows)))])


def run(path, control):
    require(not path.exists() and path.name.endswith(".json.gz"), "Use a fresh output")
    signal.signal(signal.SIGTERM, stopped)
    env = versions()
    require(env == control["environment"], "Environment changed")
    assets = runtime_assets()
    require(all(sha(v) == control["assets"][k] for k, v in assets.items()), "Runtime inputs changed")
    key = secrets.token_hex(8)
    scratch = Path(tempfile.mkdtemp(prefix="flesh-apps-" + key + "-", dir="/private/tmp"))
    print("Scratch", scratch, flush=True)
    report = dict(id=key, baseline=control["id"], started=now(), environment=env, sources=study.hashes(),
                  runner=file_sha(Path(__file__)), complete=False, queues=[])
    with path.open("xb") as output:
        try:
            with serve(assets) as site:
                site.assets["inbox.js"] = study.queue_source()
                report["queueScript"] = sha(site.assets["inbox.js"])
                for driver in DRIVERS:
                    with browser(driver, site.origin, key, scratch) as (client, launch):
                        report["queues"].append(launch)
                        study.queue(site, driver, client, launch)
            require(site.errors == 0, "Server error")
            report.update(issued=len(site.cases), ended=now(), health=thermal(), complete=True)
            validate(report, control)
        finally:
            output.write(gzip.compress(encode(report), compresslevel=6, mtime=0))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["panels", "record", "verify"])
    parser.add_argument("baseline", type=Path)
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    control = read(args.baseline)
    if args.mode == "panels":
        check_panels(strict_json(gzip.decompress(args.path.read_bytes())), control)
        return
    # A different range of synthetic work orders in a fresh process and on a fresh origin.
    study.JOBS = range(401, 501)
    if args.mode == "record":
        run(args.path, control)
    else:
        validate(strict_json(gzip.decompress(args.path.read_bytes())), control)


if __name__ == "__main__":
    main()
