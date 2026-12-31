"""Balanced warm runs of the server-verified demo and visual comparisons."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from statistics import median
from time import perf_counter

from agent_browser.engines import launch
from agent_browser.run import example, execute, visual

MODES = ["chromium", "blood", "playwright", "servo"]


def collect(out, modes=MODES):
    out.mkdir(parents=True)
    rows = []
    for block in range(4):
        for name in modes[block % len(modes) :] + modes[: block % len(modes)]:
            print(block, name, flush=True)
            start = perf_counter()
            with launch(name) as browser:
                launch_ms = 1000 * (perf_counter() - start)
                for i in range(-1, 6):
                    with example() as (plan, ledger):
                        prefix = f"{block}-{i}-{name}"
                        record, _ = execute(browser, plan, out, prefix, ledger)
                    if i == -1:
                        continue
                    rows.append(
                        dict(
                            round=block,
                            visit=i,
                            engine=name,
                            launch_ms=launch_ms,
                            file=f"{prefix}-6.png",
                            **record,
                        )
                    )
            (out / "measurements.json").write_text(json.dumps(rows, indent=2) + "\n")
    return rows


def score(rows, out, modes=MODES):
    # A failed or skipped run can carry stale steps and timing when records
    # are combined. Reject the set before reading images or reporting medians.
    if any(r.get("pass", True) is not True or r.get("error") for r in rows):
        raise ValueError("Cannot score a failed, indeterminate or skipped run")
    lookup = {(r["round"], r["visit"], r["engine"]): r for r in rows}
    expected = {(b, v, e) for b in range(4) for v in range(6) for e in modes}
    if set(lookup) != expected or len(rows) != len(expected):
        raise ValueError("Missing or duplicate observations")
    manifest_file = out / "images.json"
    manifest = json.loads(manifest_file.read_text()) if manifest_file.exists() else {}

    def image_for(row):
        name = row["file"]
        if not manifest:
            return out / name
        entry = manifest[name]
        image = out / entry["file"]
        if hashlib.sha256(image.read_bytes()).hexdigest() != entry["sha256"]:
            raise ValueError("Recorded PNG changed")
        return image

    pairs = []
    for (b, v, e), row in lookup.items():
        if row["steps"][-1].get("text") != "Saved River Bend":
            raise ValueError("Invalid final state")
        if e == modes[0]:
            continue
        ref = lookup[b, v, modes[0]]
        files = [image_for(x) for x in (ref, row)]
        pairs.append(dict(name=row["file"], a=str(files[0]), b=str(files[1])))
        row["exact"] = visual(*(f.read_bytes() for f in files), 0, 0)
    script = Path(__file__).resolve().parents[1] / "assignment" / "compare.cjs"
    images = json.loads(
        subprocess.check_output(["node", script], input=json.dumps(pairs).encode())
    )
    comparisons = {p["name"]: p for p in images["pairs"]}
    if len(comparisons) != len(pairs):
        raise ValueError("Missing screenshot result")
    summary = {}
    for name in modes:
        group = [x for x in rows if x["engine"] == name]
        values = sorted(x["task_ms"] for x in group)
        times = dict(
            median_ms=median(values),
            p95_ms=values[22],
            n=len(values),
            launch_ms=median(r["launch_ms"] for r in group if r["visit"] == 0),
        )
        if name != modes[0]:
            times["exact"] = sum(r["exact"]["pass"] for r in group)
            times["playwright"] = sum(
                comparisons[r["file"]]["defaultPass"] for r in group
            )
        summary[name] = times
    data = {"summary": summary, "comparator": images}
    print(json.dumps(summary, indent=2))
    (out / "scored.json").write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--score-only", action="store_true")
    parser.add_argument(
        "--native-pair",
        action="store_true",
        help="Playwright native launch vs direct Blood",
    )
    args = parser.parse_args()
    modes = ["native", "blood"] if args.native_pair else MODES
    raw = (
        json.loads((args.out / "measurements.json").read_text())
        if args.score_only
        else collect(args.out, modes)
    )
    score(raw, args.out, modes)
