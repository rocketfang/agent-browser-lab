"""Record one reference queue per guard window. Compare only fully observed 100-job arms."""
import argparse
import gzip
from pathlib import Path
import secrets
import signal
from statistics import median
import tempfile

from session import check_runs, inspect_tickets, study
from audit import memory, p95, read
from cases import DRIVERS
from inputs import encode, runtime_assets, sha
from machines import browser, file_sha, require, strict_json, thermal, versions
from run import now, stopped
from server import serve

HERE = Path(__file__).resolve().parent


def load(path):
    return strict_json(gzip.decompress(path.read_bytes()))


def record(path, driver, control):
    require(not path.exists() and path.name.endswith(".json.gz"), "Use an unused path")
    signal.signal(signal.SIGTERM, stopped)
    metadata = versions()
    require(metadata == control["environment"], "Toolchain changed")
    assets = runtime_assets()
    require(all(sha(v) == control["assets"][k] for k, v in assets.items()), "Framework changed")
    key = secrets.token_hex(8)
    scratch = Path(tempfile.mkdtemp(prefix="flesh-apps-" + key + "-", dir="/private/tmp"))
    print("Scratch", scratch, flush=True)
    report = dict(id=key, baseline=control["id"], started=now(), environment=metadata, sources=study.hashes(),
                  runner=file_sha(Path(__file__)), parent=file_sha(HERE / "session.py"), complete=False, queues=[])
    with path.open("xb") as output:
        try:
            with serve(assets) as site:
                site.assets["inbox.js"] = study.queue_source()
                report["queueScript"] = sha(site.assets["inbox.js"])
                with browser(driver, site.origin, key, scratch) as (client, launch):
                    report["queues"].append(launch)
                    study.queue(site, driver, client, launch)
            require(site.errors == 0 and len(site.cases) == 100 and inspect_tickets(launch) == 100,
                    "Incomplete reference run")
            report.update(issued=len(site.cases), ended=now(), health=thermal(), complete=True)
            print("Verified", driver, report["issued"], flush=True)
        finally:
            output.write(gzip.compress(encode(report), compresslevel=6, mtime=0))


def completed_flesh(doc, control):
    check_runs(doc, control)
    require(not doc["complete"] and doc["runner"] == file_sha(HERE / "session.py"),
            "Expected interrupted recording")
    first, partial = doc["queues"]
    require(first["driver"] == "flesh" and inspect_tickets(first) == 100, "Missing Flesh observations")
    require(partial["driver"] == "playwright", "Unexpected second process")
    # Acknowledged writes are checked even when the process was stopped between the reply and the memory sample.
    count = 0
    for seed, row in zip(study.JOBS, partial["jobs"], strict=True):
        require(seed == row["seed"] and row["driver"] == "playwright", "Mismatched job")
        if "open" in row:
            require(seed == study.JOBS.start + count and study.queued_ok(row), "Unconfirmed submission")
            count += 1
        else:
            require(not row["ledger"]["submitted"] and not row["ledger"]["writes"], "Unexpected submission")
    require(0 < count < 100, "Expected partial reference run")
    print("Excluded the interrupted Playwright queue with", count, "verified submissions.")
    return first


def compare(control, files):
    docs = [load(path) for path in files]
    require(len({doc["id"] for doc in docs}) == len(docs) == 3, "Duplicate recording")
    arms = [completed_flesh(docs[0], control)]
    seen = set()
    for doc in docs:
        for launch in doc["queues"]:
            for row in launch["jobs"]:
                require(row["case"] not in seen, "Reused work order")
                seen.add(row["case"])
    for driver, doc in zip(DRIVERS[1:], docs[1:], strict=True):
        check_runs(doc, control)
        require(doc["parent"] == file_sha(HERE / "session.py") and doc["runner"] == file_sha(Path(__file__)),
                "Changed runner")
        arm, = doc["queues"]
        require(doc["complete"] and arm["driver"] == driver and doc["issued"] == inspect_tickets(arm) == 100,
                "Unmatched reference queue")
        arms.append(arm)
    for launch in arms:
        require(launch["health"]["pressure"] == 1 and len(launch["healthChecks"]) == 3
                and all(h["pressure"] == 1 for h in launch["healthChecks"]), "Missing pressure sample")
        jobs = launch["jobs"]
        times = [r["totalMs"] for r in jobs[1:]]
        print(launch["driver"], "100 verified. 99 transitions p50/p95 ms, physical MiB median, first/last ten, max, RSS",
              [round(v, 2) for v in (median(times), p95(times), median(map(memory, jobs)),
                                     median(map(memory, jobs[:10])), median(map(memory, jobs[-10:])),
                                     max(map(memory, jobs)), median(memory(r, "resident") for r in jobs))])
    for arm in arms[1:]:
        ratios = [b["totalMs"] / a["totalMs"] for a, b in zip(arms[0]["jobs"][1:], arm["jobs"][1:], strict=True)]
        print("Flesh vs", arm["driver"], "wins", sum(x > 1 for x in ratios), "/ 99, paired ratio", round(median(ratios), 3))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["playwright", "cdp", "verify"])
    parser.add_argument("baseline", type=Path)
    parser.add_argument("paths", type=Path, nargs="+")
    args = parser.parse_args()
    study.JOBS = range(401, 501)
    control = read(args.baseline)
    if args.mode == "verify":
        compare(control, args.paths)
    else:
        path, = args.paths
        record(path, args.mode, control)


if __name__ == "__main__":
    main()
