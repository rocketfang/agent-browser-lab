"""Compare two complete, independent recordings of the same five apps. Offline only."""
import argparse
from collections import Counter
import gzip
from pathlib import Path
from statistics import median
import sys

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from audit import all_rows, assess, fault_detected, good_pairs, memory, p95, picture, read, verify_memory  # noqa: E402
from cases import APPS, DRIVERS, FAULTS  # noqa: E402
from machines import FLESH_SOURCE, PRE_SCROLL_SOURCE, require, strict_json  # noqa: E402


def recorded_rows(report):
    rows = all_rows(report) + [run["warm"] for run in report["runs"]]
    rows.extend(row for launch in report["diagnostics"]
                for key in ("views", "probes", "capabilities") for row in launch[key])
    return rows


def case_ids(report):
    rows = recorded_rows(report)
    ids = {r["case"] for r in rows}
    require(len(rows) == len(ids) == report["issued"] == 423, "Missing independent cases")
    return ids


def inspect_interrupted(path, control, seen):
    """Audit recorded cases only. An in-flight visit can be missing from an interrupted archive."""
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        partial = strict_json(stream.read())
    require(partial["complete"] is False and partial["id"] != control["id"]
            and partial["environment"] == control["environment"] and partial["assets"] == control["assets"],
            "Wrong interrupted run")
    require(0 < len(partial["runs"]) < len(control["runs"]), "Expected only a prefix of launches")
    rows = recorded_rows(partial)
    require(len({r["case"] for r in rows}) == len(rows), "Repeated interrupted case")
    for r in rows:
        require(r["case"] not in seen, "Ledger reused across sessions")
        seen.add(r["case"])
    for section, keys in (("diagnostics", ("views", "probes", "capabilities")), ("runs", ("visits",))):
        for i, launch in enumerate(partial[section]):
            ref = control[section][i]
            require((launch["driver"], launch.get("block")) == (ref["driver"], ref.get("block")),
                    "Wrong launch order")
            if section == "runs":
                require(assess(launch["warm"]) == "pass", "Bad interrupted warmup")
            for key in keys:
                for j, r in enumerate(launch[key]):
                    require(all(r[k] == ref[key][j][k] for k in ("driver", "app", "seed", "lag", "fault", "document")),
                            "Unexpected interrupted case")
                    if key == "capabilities":
                        require(r["ledger"]["submitted"] == r["ledger"]["writes"] == [], "Unexpected submission")
                    else:
                        verify_memory(r)
                        require(fault_detected(r) if key == "probes" else assess(r) == "pass", "Unexpected ledger")
                        if key == "views":
                            picture(r)
    return len(rows)


def verify_comparison(before, after):
    """Both inputs must already have passed audit.read, including their exact source manifests."""
    old, new = before["environment"], after["environment"]
    require(old["source"] == PRE_SCROLL_SOURCE and new["source"] == FLESH_SOURCE, "Wrong build order")
    require(old.keys() == new.keys() and
            all(old[k] == new[k] for k in old.keys() - {"fleshSHA", "source", "inputs"}),
            "Platform or comparison tools changed")
    changed = {k for k in old["inputs"] if old["inputs"][k] != new["inputs"].get(k)}
    require(old["inputs"].keys() == new["inputs"].keys() and
            changed == {"benchmarks/apps/machines.py", "benchmarks/apps/audit.py"},
            "Benchmark methodology changed")
    require(before["assets"] == after["assets"], "Application bytes changed")
    require(before["id"] != after["id"] and case_ids(before).isdisjoint(case_ids(after)), "Reused session or ledger")
    for report in (before, after):
        for launch in report["diagnostics"]:
            require(launch["health"]["pressure"] == 1, "Pressure during diagnostics")
            require([p["fault"] for p in launch["probes"]] == list(FAULTS)
                    and all(fault_detected(r) for r in launch["probes"]), "Fault escaped detection")
        for launch in report["runs"] + report["diagnostics"]:
            require(0 < launch["health"]["cpu"] < 82 and 0 < launch["health"]["gpu"] < 82,
                    "Invalid launch temperature")
    for left, right in zip(all_rows(before), all_rows(after), strict=True):
        keys = ("driver", "app", "seed", "lag", "fault", "document")
        require(all(left[k] == right[k] for k in keys), "Unmatched comparison")
        if (left["driver"], left["app"]) == ("flesh", "stock"):
            require(assess(left) == "action failed" and left["act"]["completed"] == 2
                    and not left["ledger"]["submitted"] and not left["ledger"]["writes"], "Wrong baseline failure")
        else:
            require(assess(left) == "pass", "Changed baseline")
        require(assess(right) == "pass", f"Failed {right['driver']} {right['app']} visit: {assess(right)}")
    require(all(assess(row) == "pass" for s in after["diagnostics"] for row in s["views"]),
            "Incomplete visual controls")


def time_ms(row, actions=False):
    return row["totalMs"] - (row["openMs"] if actions else 0)


def paired(pairs, ref, *, actions=False):
    ratios = [time_ms(p[ref], actions) / time_ms(p["flesh"], actions) for p in pairs]
    return dict(ratio=round(median(ratios), 3), faster=sum(x > 1 for x in ratios), n=len(ratios))


def describe(pairs, driver):
    rows = [p[driver] for p in pairs]
    t = [time_ms(r) for r in rows]
    return {k: round(v, 2) for k, v in dict(p50=median(t), p95=p95(t), sumMs=sum(t),
            actions=median(time_ms(r, True) for r in rows),
            physical=median(memory(r) for r in rows), rss=median(memory(r, "resident") for r in rows)).items()}


def summary(before, after):
    print("Verified both 423-case recordings, independent ledgers, same fixtures and controls.")
    for report in (before, after):
        for d in DRIVERS:
            rows = [r for r in all_rows(report) if r["driver"] == d]
            print(report["started"], d, dict(Counter(map(assess, rows))),
                  "attempts ms", round(sum(map(time_ms, rows)), 2))
    for scope in ("all", "stock", "previously successful"):
        for lag in (0, 40, None):
            group = good_pairs(after, lag=lag)
            if scope != "all":
                group = [p for p in group if (p["flesh"]["app"] == "stock") == (scope == "stock")]
            print(scope, lag, len(group), "pairs")
            for d in DRIVERS:
                print(" ", d, describe(group, d))
                if d != "flesh":
                    print("  reference/Flesh", paired(group, d), "actions", paired(group, d, actions=True))
            if scope == "previously successful":
                original = good_pairs(before, lag=lag)
                print("  original Flesh", describe(original, "flesh"))
    for app in APPS:
        print(app, [paired(good_pairs(after, app), d) for d in ("playwright", "cdp")])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("file", type=Path)
    cli.add_argument("--before", type=Path, default=HERE / "macos.json.gz")
    cli.add_argument("--partial", type=Path, action="append", default=[])
    args = cli.parse_args()
    a, b = read(args.before), read(args.file)
    verify_comparison(a, b)
    seen = case_ids(a) | case_ids(b)
    for path in args.partial:
        print(path.name, inspect_interrupted(path, b, seen), "recorded cases checked, excluded from timings")
    summary(a, b)
