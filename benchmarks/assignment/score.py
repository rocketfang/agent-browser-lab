import csv
import json
import math
import subprocess
from pathlib import Path
from statistics import median as med

from PIL import Image, ImageChops

base = Path("raw")
rows = list(csv.DictReader((base / "trials.csv").open()))
assert len(rows) == 288
for r in rows:
    action = r["task"] != "read"
    assert int(r["clicks"]) == (2 if action else 0)
    assert r["result"] == ("Assigned to " + r["site"] if action else "Choose a site")
    assert (float(r["image_ms"]) > 0) == (r["task"] == "png")
assert len(set((r["job"], r["site"], r["task"]) for r in rows)) == 72
assert len(set((r["engine"], r["driver"], r["job"]) for r in rows)) == 288
out = []
pairs = []
for driver in ["direct", "playwright"]:
    for task in ["read", "act", "png"]:
        result = {"driver": driver, "task": task}
        for engine in ["blood", "chromium"]:
            a = [
                r
                for r in rows
                if r["driver"] == driver and r["engine"] == engine and r["task"] == task
            ]
            assert len(a) == 24
            x = sorted(float(r["total_ms"]) for r in a)
            result[engine] = med(x)
            result[engine + "_p95"] = x[math.ceil(0.95 * len(x)) - 1]
            result[engine + "_capture"] = med(float(r["image_ms"]) for r in a)
            result[engine + "_blocks"] = [
                med(float(r["total_ms"]) for r in a if int(r["block"]) == b)
                for b in range(4)
            ]
        result["ratio"] = result["chromium"] / result["blood"]
        result["block_ratios"] = [
            c / b for c, b in zip(result["chromium_blocks"], result["blood_blocks"])
        ]
        out.append(result)
        print(
            driver,
            task,
            "Blood",
            round(result["blood"], 2),
            "Chromium",
            round(result["chromium"], 2),
            "speed",
            round(result["ratio"], 2),
            "blocks",
            *(round(v, 2) for v in result["block_ratios"]),
        )
    pairs.append(
        dict(name=driver, a=f"raw/chromium-{driver}.png", b=f"raw/blood-{driver}.png")
    )
images = json.loads(
    subprocess.check_output(["node", "compare.cjs"], input=json.dumps(pairs).encode())
)
for p, t in zip(pairs, images["pairs"]):
    a, b = [Image.open(p[k]).convert("RGB") for k in ("a", "b")]
    assert a.size == b.size == (960, 600)
    t["rgb_changes"] = sum(
        rgb != (0, 0, 0) for rgb in ImageChops.difference(a, b).getdata()
    )
print(images)
(base / "summary.json").write_text(
    json.dumps({"tables": out, "images": images}, indent=2) + "\n"
)
