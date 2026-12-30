"""Single sequential macOS session. Every operation and every ledger is unique, including faults."""
import argparse
import base64
import datetime as dt
import gzip
from pathlib import Path
import secrets
import signal
import tempfile
import time

from cases import APPS, CAPS, DRIVERS, FAULTS, FIELDS, FINAL, GESTURES, check, click, goto, plan
from inputs import encode, runtime_assets, sha
from machines import browser, elapsed, require, sample, thermal, versions
from matrix import ORDERS, visits
from server import serve
from audit import assess, summarize, verify


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def dispatch(client, steps, fields, tag, reset=False):
    result = client.send(steps, "none", reset=reset, selectors=fields, operation_id=tag)
    return {key: result[key] for key in ("ok", "completed", "texts", "error", "retrySafe") if key in result}


def base(case, driver):
    return dict(driver=driver, app=case.app, seed=case.seed, lag=case.lag, fault=case.fault,
                case=case.key, ledger=case.log, assets=case.fetched, document=sha(case.html))


def workflow(site, driver, client, app, seed, lag=0, fault="", capture=False):
    case, url = site.case(app, seed, lag, fault)
    row = base(case, driver)
    first, rest, expected, _ = plan(app, seed, url, fault)
    start = time.perf_counter_ns()
    row["open"] = dispatch(client, first, FIELDS, case.key + "-open", True)
    row["openMs"] = elapsed(start)
    if row["open"].get("texts") == expected:
        row["act"] = dispatch(client, rest, FINAL, case.key + "-act")
    row["totalMs"] = elapsed(start)
    row["memory"] = sample(client.proc, driver)
    if not row.get("act", {}).get("ok"):
        # This read cannot dispatch any step. Never repeat or resume a failed batch.
        row["diagnostic"] = client.texts(FIELDS + FINAL + ["#matches", "#chosen", "#discount"])[0]
    if capture:
        result, _ = client.request("tools/call", dict(name="flesh_screenshot", arguments={}))
        content, = result["content"]
        require(content["type"] == "image" and content["mimeType"] == "image/png", "Missing screenshot")
        png = base64.b64decode(content["data"], validate=True)
        row["png"] = content["data"]
        row["pngSHA"] = sha(png)
    return row


def capability(site, driver, client, kind):
    case, url = site.case(kind, 0)
    row = base(case, driver)
    if kind == "platform":
        fields = ["#" + k for k in CAPS] + ["#problem"]
        row["result"] = dispatch(client, [goto(url), check("finished", "Finished")], fields, case.key, True)
    else:
        fields = ["#result", "#problem"]
        steps = [goto(url), check("ready", "Ready")]
        if kind == "file" and driver == "flesh":
            row["unsupported"] = "No file input action"
        else:
            if kind == "picker":
                steps.extend(dict(op="press", selector="#pick", value=key) for key in ("ArrowDown", "Enter"))
            elif kind == "file":
                steps.append(dict(op="file", selector="#pick"))
            else:
                target = click("pick")
                if kind == "frame" and driver != "flesh":
                    target["frame"] = True
                if kind == "shadow" and driver == "cdp":
                    target["shadow"] = True
                steps.append(target)
            steps.append(check("result", "Chosen"))
        row["result"] = dispatch(client, steps, fields, case.key, True)
    if not row["result"]["ok"]:
        row["diagnostic"] = client.texts(fields)[0]
    return row


def run(report, site, scratch):
    # Dedicated untimed processes keep screenshot and fault work out of memory comparisons.
    for driver in DRIVERS:
        with browser(driver, site.origin, report["id"], scratch) as (client, launch):
            report["diagnostics"].append(launch)
            launch.update(views=[], probes=[], capabilities=[])
            for app in APPS:
                row = workflow(site, driver, client, app, 55, capture=True)
                launch["views"].append(row)
                print("View", driver, app, assess(row), row.get("diagnostic", [])[:3], flush=True)
            for fault in FAULTS:
                row = workflow(site, driver, client, "address", 71, fault=fault)
                launch["probes"].append(row)
                print("Fault", driver, fault, assess(row), len(row["ledger"]["writes"]), flush=True)
            for kind in ("platform", *GESTURES):
                row = capability(site, driver, client, kind)
                launch["capabilities"].append(row)
                print("Capability", driver, kind, row["result"].get("texts", row.get("diagnostic")), flush=True)
    for block, order in enumerate(ORDERS):
        for driver in order:
            with browser(driver, site.origin, report["id"], scratch) as (client, launch):
                launch.update(block=block, visits=[])
                report["runs"].append(launch)
                warm = launch["warm"] = workflow(site, driver, client, "address", 100 + block)
                require(assess(warm) == "pass", f"{driver} warmup failed {assess(warm)}")
                for app, seed, lag in visits(block):
                    row = workflow(site, driver, client, app, seed, lag)
                    launch["visits"].append(row)
                print("Block", block + 1, driver, sum(assess(r) == "pass" for r in launch["visits"]),
                      "of", len(launch["visits"]), "ready", launch["readyMs"], "ms", launch["health"], flush=True)


def stopped(*_):
    raise SystemExit("Stopped by resource guard. No replays.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    require(args.output.name.endswith(".json.gz") and not args.output.exists(), "Choose an unused .json.gz file")
    signal.signal(signal.SIGTERM, stopped)
    metadata = versions()
    assets = runtime_assets()
    key = secrets.token_hex(8)
    scratch = Path(tempfile.mkdtemp(prefix="flesh-apps-" + key + "-", dir="/private/tmp"))
    print("Scratch", scratch, flush=True)
    report = dict(version=1, id=key, environment=metadata, started=now(), diagnostics=[], runs=[], complete=False)
    with args.output.open("xb") as stream:
        try:
            with serve(assets) as site:
                report["assets"] = site.manifest()
                run(report, site, scratch)
            # HTTP server closes all connections and joins request handlers before the last audit.
            require(site.errors == 0, "Unexpected server error")
            report.update(ended=now(), health=thermal(), issued=len(site.cases), complete=True)
            verify(report)
        finally:
            stream.write(gzip.compress(encode(report), compresslevel=6, mtime=0))
    summarize(report)


if __name__ == "__main__":
    main()
