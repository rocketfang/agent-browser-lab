"""Re-score raw results offline. Report failures even when their timings are ineligible."""
import argparse
import base64
from collections import Counter
import datetime as dt
import gzip
import io
import math
from pathlib import Path
from statistics import median

from PIL import Image, ImageChops, ImageStat

from cases import (APPS, CAPS, DRIVERS, FAULTS, FRAMEWORK, GESTURES, VIEWPORT, expected_log, fixture, plan)
from inputs import PACKAGES, WEB, encode, sha, source_hashes
from machines import (BROWSER, CHROME_SHA, FLESH_SHA, FLESH_SOURCE, PRE_SCROLL_BINARY, PRE_SCROLL_INPUTS,
                      PRE_SCROLL_SOURCE, PW, require, source_id, strict_json)
from matrix import ORDERS, visits
from server import page


def assess(row):
    app, seed = row["app"], row["seed"]
    first, rest, initial, final = plan(app, seed, "/", row["fault"])
    log = row["ledger"]
    expected = expected_log(app, seed)
    if log["leaked"]:
        return "state leak"
    if len(log["writes"]) > 1:
        return "multiple writes"
    if log["writes"] and encode(log["writes"]) != encode(expected["writes"]):
        return "wrong write"
    if not row["open"]["ok"]:
        return "open failed"
    if row["open"].get("texts") != initial or len(first) != row["open"]["completed"]:
        return "initial UI"
    if not row.get("act", {}).get("ok"):
        return "failed after commit" if log["writes"] else "action failed"
    if row["act"].get("texts") != final or len(rest) != row["act"]["completed"]:
        return "final UI"
    if encode(log) != encode(expected):
        return "ledger"
    assets = {"app.js", "app.css", app + ".js"}
    if app in FRAMEWORK:
        assets.add(FRAMEWORK[app])
    if app == "notes":
        assets.add("codemirror.css")
    if app == "calendar":
        assets.add("schedule.js")
    return "pass" if assets.issubset(row["assets"]) else "resources"


def fault_detected(row):
    fault = row["fault"]
    actual = assess(row)
    if actual != {"wrong": "wrong write", "duplicate": "multiple writes",
                  "conflict": "action failed", "postsave": "failed after commit"}[fault]:
        return False
    if encode(row["ledger"]) != encode(expected_log(row["app"], row["seed"], fault)):
        return False
    _, steps, initial, final = plan(row["app"], row["seed"], "/", fault)
    if row["open"].get("texts") != initial:
        return False
    receipt = row.get("act", {})
    if fault in ("duplicate", "wrong"):
        return receipt.get("ok") is True and receipt["texts"] == final
    expected = "Receipt unavailable" if fault == "postsave" else "Version conflict"
    return (receipt.get("ok") is False and receipt["completed"] == len(steps) - 1
            and receipt["retrySafe"] is False and row["diagnostic"][5] == expected)


def verify_memory(row):
    parts = row["memory"]
    kinds = Counter(p["kind"] for p in parts)
    if row["driver"] == "flesh":
        require(kinds == {"flesh": 1}, "Flesh used helper processes")
    else:
        require(kinds["node"] == 1 and kinds["chromium"] >= 1 and not kinds["flesh"], "Missing Chromium tree")
    for part in parts:
        require(part["kind"] in ("node", "chromium", "child", "flesh"), "Unknown process")
        for field in ("physical", "resident"):
            require(type(part[field]) is int and part[field] > 0, "Invalid memory")


def picture(row):
    png = base64.b64decode(row["png"], validate=True)
    require(sha(png) == row["pngSHA"], "Changed screenshot")
    with Image.open(io.BytesIO(png)) as image:
        require(image.size == VIEWPORT and image.format == "PNG", "Wrong screenshot")
        rgb = image.convert("RGB")
        require(max(ImageStat.Stat(rgb).stddev) > 2, "Blank capture")
        return rgb


def verify_build(env):
    require((env["playwright"], env["chromium"], env["shellSHA"]) == (PW, BROWSER, CHROME_SHA),
            "Unexpected Chromium or Playwright build")
    current = source_hashes()
    if env["source"] == PRE_SCROLL_SOURCE:
        require(env["fleshSHA"] == PRE_SCROLL_BINARY and sha(encode(env["inputs"])) == PRE_SCROLL_INPUTS,
                "Changed pre-scroll build or manifest")
        # Only build selection and the offline verifier changed. The workflow,
        # site, client, timing loop, matrix, and comparison drivers stay fixed.
        exceptions = {"benchmarks/apps/audit.py", "benchmarks/apps/machines.py"}
        require(current.keys() == env["inputs"].keys()
                and all(current[k] == env["inputs"][k] for k in current.keys() - exceptions),
                "Pre-scroll benchmark inputs changed")
    else:
        require(len(FLESH_SHA) == 64 and env["fleshSHA"] == FLESH_SHA
                and env["source"] == FLESH_SOURCE == source_id() and env["inputs"] == current,
                "Unexpected Flesh build or inputs")


def verify(report):
    require(report["version"] == 1 and report["complete"] is True, "Partial run")
    require(dt.datetime.fromisoformat(report["ended"]) > dt.datetime.fromisoformat(report["started"]),
            "Bad session times")
    env = report["environment"]
    verify_build(env)
    require(env["arch"] == "arm64" and tuple(env["viewport"]) == VIEWPORT, "Wrong host or viewport")
    require(env["packages"] == {k: v[0] for k, v in PACKAGES.items()}, "Wrong framework versions")
    require(report["health"]["pressure"] == 1, "Pressure at handoff")
    for path in WEB.iterdir():
        if path.suffix in (".js", ".css"):
            require(report["assets"][path.name] == sha(path.read_bytes()), "Wrong local asset")
    require(all(len(report["assets"][f]) == 64 for f in ("react.js", "vue.js", "codemirror.js", "codemirror.css")),
            "Runtime identifiers missing")
    seen = set()

    def receipt(r, count):
        require(type(r["completed"]) is int and 0 <= r["completed"] <= count and type(r["ok"]) is bool,
                "Invalid receipt")
        if r["ok"]:
            require(r["completed"] == count and isinstance(r["texts"], list), "Short success")
        else:
            require(r["retrySafe"] is False and r["error"] and "texts" not in r, "Invalid failure")

    def check(row, driver, app, seed, lag=0, fault="", capture=False):
        require((row["driver"], row["app"], row["seed"], row["lag"], row["fault"]) ==
                (driver, app, seed, lag, fault), "Unmatched visit")
        require(len(bytes.fromhex(row["case"])) == 16 and row["case"] not in seen, "Repeated or invalid case")
        seen.add(row["case"])
        require(set(row["assets"]) <= set(report["assets"]), "Unregistered input")
        if app in (*GESTURES, "platform"):
            require(row["document"] == sha(page(app, app)), "Unexpected page")
            require(row["ledger"]["writes"] == row["ledger"]["submitted"] == [], "Capability probe wrote data")
            expected = 2 if app == "platform" or (app == "file" and driver == "flesh") else 5 if app == "picker" else 4
            receipt(row["result"], expected)
            require(("unsupported" in row) == (app == "file" and driver == "flesh"), "Unexplained skip")
            return
        require(row["document"] == sha(page(app, fixture(app, seed)[1])), "Unexpected app document")
        first, steps, initial, _ = plan(app, seed, "/", fault)
        receipt(row["open"], len(first))
        require(("act" in row) == (row["open"].get("texts") == initial), "Wrong conditional branch")
        if "act" in row:
            receipt(row["act"], len(steps))
        require(0 < row["openMs"] <= row["totalMs"] < 35000, "Invalid timing")
        verify_memory(row)
        if capture:
            picture(row)
        if fault:
            require(assess(row) != "pass", "Credited a deliberately faulty transaction")

    require([d["driver"] for d in report["diagnostics"]] == list(DRIVERS), "Incomplete diagnostics")
    for session in report["diagnostics"]:
        driver = session["driver"]
        for row, app in zip(session["views"], APPS, strict=True):
            check(row, driver, app, 55, capture=True)
        for row, fault in zip(session["probes"], FAULTS, strict=True):
            check(row, driver, "address", 71, fault=fault)
        for row, kind in zip(session["capabilities"], ("platform", *GESTURES), strict=True):
            check(row, driver, kind, 0)
    schedule = [(i, driver) for i, order in enumerate(ORDERS) for driver in order]
    for launch, (block, driver) in zip(report["runs"], schedule, strict=True):
        require((launch["block"], launch["driver"]) == (block, driver), "Wrong launch order")
        require(launch["health"]["pressure"] == 1 and 0 < launch["readyMs"] < 15000, "Wrong preflight")
        check(launch["warm"], driver, "address", 100 + block)
        require(assess(launch["warm"]) == "pass", "Bad warmup")
        for row, (app, seed, lag) in zip(launch["visits"], visits(block), strict=True):
            check(row, driver, app, seed, lag)
    require(len(seen) == report["issued"], "Ledger count mismatch")
    return report


def p95(values):
    return sorted(values)[math.ceil(0.95 * len(values)) - 1]


def memory(row, metric="physical", browser_only=False):
    return sum(p[metric] for p in row["memory"] if not browser_only or p["kind"] != "node") / (1024 ** 2)


def difference(a, b):
    rgb = ImageChops.difference(picture(a), picture(b))
    r, g, blue = rgb.split()
    histogram = ImageChops.lighter(ImageChops.lighter(r, g), blue).histogram()
    return {"changed": sum(histogram[1:]), "over16": sum(histogram[17:]), "pixels": sum(histogram),
            "meanChannelDiff": round(sum(ImageStat.Stat(rgb).mean) / 3, 4)}


def all_rows(report):
    return [row for launch in report["runs"] for row in launch["visits"]]


def good_pairs(report, app=None, lag=None, drivers=DRIVERS):
    sets = {d: {} for d in drivers}
    for r in all_rows(report):
        if r["driver"] not in drivers or (app and app != r["app"]) or (lag is not None and lag != r["lag"]):
            continue
        if assess(r) == "pass":
            sets[r["driver"]][r["app"], r["seed"], r["lag"]] = r
    return [{d: sets[d][key] for d in drivers} for key in sorted(set.intersection(*(set(s) for s in sets.values())))]


def summarize(report):
    print("Verified", report["issued"], "isolated cases", report["started"], report["ended"])
    rows = all_rows(report)
    for session in report["diagnostics"]:
        driver = session["driver"]
        times = [s["readyMs"] for s in report["runs"] if s["driver"] == driver]
        print(driver, "startup", round(median(times), 2), "ms, fault checks", sum(map(fault_detected, session["probes"])))
        print("  results", {a: dict(Counter(assess(r) for r in rows if r["driver"] == driver and r["app"] == a)) for a in APPS})
        platform, *gestures = session["capabilities"]
        statuses = platform["result"].get("texts", platform.get("diagnostic"))
        print("  platform", dict(zip(CAPS, statuses)), "gestures", {r["app"]: r["result"].get("texts") == ["Chosen", ""] for r in gestures})
    views = {s["driver"]: s["views"] for s in report["diagnostics"]}
    for a, b in zip(views["flesh"], views["playwright"], strict=True):
        if assess(a) == assess(b) == "pass":
            print("  image", a["app"], difference(a, b))
    for lag in (0, 40, None):
        for app in (*APPS, None):
            pairs = good_pairs(report, app, lag)
            if not pairs:
                continue
            print(app, lag, len(pairs), "p50/p95 ms, footprint/RSS MiB")
            for driver in DRIVERS:
                subset = [p[driver] for p in pairs]
                t = [r["totalMs"] for r in subset]
                print(" ", driver, *(round(x, 2) for x in (median(t), p95(t), median(memory(r) for r in subset),
                                                         median(memory(r, "resident") for r in subset))))


def read(path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return verify(strict_json(f.read()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    summarize(read(parser.parse_args().file))
