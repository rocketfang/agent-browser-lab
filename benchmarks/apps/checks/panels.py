"""Replay just the nine instrumented stock layouts on Flesh. Exclude these from timing."""
import argparse
import gzip
from pathlib import Path
import secrets
import signal
import sys

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from audit import assess, read, verify_memory  # noqa: E402
from cases import VIEWPORT, fixture  # noqa: E402
from checks.scroll import case_ids  # noqa: E402
from followup import study  # noqa: E402
from inputs import encode, sha  # noqa: E402
from machines import FLESH_SOURCE, browser, require, strict_json, thermal, versions  # noqa: E402
from run import now, stopped  # noqa: E402
from server import page, serve  # noqa: E402


def verify(report, control):
    require(report["complete"] and report["baseline"] == control["id"] != report["id"]
            and report["sources"] == study.hashes() and report["environment"] == control["environment"]
            and report["environment"]["source"] == FLESH_SOURCE, "Changed session or instrumentation")
    require(report["launch"]["driver"] == "flesh" and report["health"]["pressure"] == 1
            and report["launch"]["health"]["pressure"] == 1, "Bad process or pressure")
    seen = case_ids(control)
    require(report["issued"] == 9, "Wrong number of layouts")
    schedule = [(seed, v) for seed in study.SEEDS for v in study.VARIANTS]
    for (seed, variant), row in zip(schedule, report["rows"], strict=True):
        require((row["driver"], row["app"], row["seed"], row["variant"], row["lag"], row["fault"]) ==
                ("flesh", "stock", seed, variant, 0, ""), "Unexpected panel case")
        require(row["case"] not in seen and len(bytes.fromhex(row["case"])) == 16, "Repeated panel case")
        seen.add(row["case"])
        sku = fixture("stock", seed)[1]
        require(row["document"] == sha(study.instrument(page("stock", sku), variant)), "Changed layout")
        verify_memory(row)
        require(assess(row) == "pass" and row["hit"] and row["hit"][0] == "edit-" + sku, "Missed SKU")
        before, after = row["bounds"]
        require(before[0] > VIEWPORT[1] and before[3:] == [0, 0, False], "Target already visible")
        hit = row["hit"][1]
        y, top, bottom, panel, document, visible = hit
        require(visible is True and max(0, top) < y < min(VIEWPORT[1], bottom), "Hit test missed the control")
        if variant == "reveal":
            require(after == hit and after[3] > 0, "Already-revealed target moved")
        else:
            require(before == after, "App scrolled before the action")
        if variant == "document":
            require(document > 0 and panel == 0, "Expected document scrolling")
        else:
            require(document == 0 and panel > 0, "Expected panel scrolling")
    return report


def record(path, control):
    require(path.name.endswith(".json.gz") and not path.exists() and not path.is_symlink(), "Use a fresh path")
    env = versions()
    require(env == control["environment"], "Wrong build or machine")
    signal.signal(signal.SIGTERM, stopped)
    report = dict(id=secrets.token_hex(8), baseline=control["id"], environment=env, sources=study.hashes(),
                  started=now(), rows=[], complete=False)
    print("Session", report["id"], flush=True)
    with path.open("xb") as stream:
        try:
            # Stock has no external framework dependencies.
            with serve({}) as site, browser("flesh", site.origin, report["id"], None) as (client, launch):
                report["launch"] = launch
                for seed in study.SEEDS:
                    for v in study.VARIANTS:
                        report["rows"].append(study.scroll(site, "flesh", client, seed, v))
            require(site.errors == 0, "Server errors")
            report.update(issued=len(site.cases), health=thermal(), ended=now(), complete=True)
        finally:
            stream.write(gzip.compress(encode(report), mtime=0))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("control", type=Path)
    cli.add_argument("file", type=Path)
    cli.add_argument("--record", action="store_true", help="Start a new loopback recording before verifying")
    args = cli.parse_args()
    control = read(args.control)
    if args.record:
        record(args.file, control)
    with gzip.open(args.file, "rt", encoding="utf-8") as f:
        doc = verify(strict_json(f.read()), control)
    for r in doc["rows"]:
        print(r["seed"], r["variant"], r["bounds"][0], r["hit"])
