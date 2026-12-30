"""Causal checks for inventory, locator scope, keyboard behavior and long-lived framework sessions."""
import argparse
import gzip
from pathlib import Path
import secrets
import signal
from statistics import median
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from audit import assess, memory, p95, read, verify_memory  # noqa: E402
from cases import DRIVERS, FIELDS, FINAL, check, click, expected_log, fixture, goto, plan  # noqa: E402
from inputs import WEB, encode, runtime_assets, sha  # noqa: E402
from machines import NODE, SHELL, BROWSER, browser, elapsed, file_sha, require, sample, strict_json, thermal, versions  # noqa: E402
from run import base, dispatch, now, stopped, workflow  # noqa: E402
from server import page, serve  # noqa: E402

VARIANTS = ("nested", "document", "reveal")
SEEDS = (1, 9, 55)
JOBS = range(201, 301)


def hashes():
    return {p.name: file_sha(p) for p in HERE.iterdir() if p.suffix in (".py", ".mjs", ".js")}


def instrument(data, variant):
    css = b"<style>.scroll{max-height:none;overflow:visible}</style>" if variant == "document" else b""
    hook = b"<script>" + (HERE / "scroll.js").read_bytes() + b"</script>"
    return (data.replace(b"</head>", css + b"</head>").replace(b"<body>", f'<body data-variant="{variant}">'.encode())
            .replace(b"</body>", hook + b"</body>"))


class Instrument:
    def __init__(self, site, variant):
        self.site, self.variant = site, variant

    def case(self, *args):
        case, url = self.site.case(*args)
        case.html = instrument(case.html, self.variant)
        return case, url


def scroll(site, driver, client, seed, variant):
    row = workflow(Instrument(site, variant), driver, client, "stock", seed)
    bounds, hit = client.texts(["#geometry", "#hit"])[0]
    row.update(variant=variant, bounds=strict_json(bounds) if bounds else None, hit=strict_json(hit) if hit else None)
    return row


def role(site, client, kind):
    case, url = site.case(kind, 0)
    row = base(case, "flesh")
    steps = [goto(url), check("ready", "Ready"), dict(op="click", role="button", name="Choose"),
             check("result", "Chosen")]
    row["result"] = dispatch(client, steps, ["#result", "#problem"], case.key, True)
    row["actual"] = client.texts(["#result", "#problem"])[0]
    return row


def picker(site, scratch):
    case, url = site.case("picker", 0)
    row = base(case, "playwright")
    env = dict(PATH=str(NODE.parent) + ":/bin:/usr/bin", HOME=str(scratch), TMPDIR=str(scratch))
    row["result"] = strict_json(subprocess.check_output([NODE, HERE / "picker.mjs", SHELL, url], cwd=scratch,
                                                      env=env, timeout=30))
    return row


def queue_source():
    # Keep the UI and action list identical. A key in the heading prevents an old editor from satisfying readiness.
    source = (WEB / "inbox.js").read_text()
    end = "ReactDOM.createRoot(root).render(h(Inbox));"
    require(source.count(end) == 1 and source.count("' open tickets'") == 1, "Changed app")
    return (source.replace(end, (HERE / "queue.js").read_text())
            .replace("' open tickets'", "' open tickets / ' + queue[index].job")).encode()


def queue_page(rows):
    jobs = [dict(key=r["case"], job=fixture("inbox", r["seed"])[1]) for r in rows]
    boot = b'<script type="application/json" id="queue">' + encode(jobs) + b'</script>'
    return page("inbox", jobs[0]["job"]).replace(b'<script src="app.js">', boot + b'<script src="app.js">')


def queued_ok(row):
    _, actions, first, final = plan("inbox", row["seed"], "/")
    first[0] += " / " + first[1]
    expected = expected_log("inbox", row["seed"])
    expected["visits"] = int(row["seed"] == JOBS.start)
    return (row["open"] == dict(ok=True, completed=2, texts=first)
            and row.get("act") == dict(ok=True, completed=len(actions), texts=final)
            and encode(row["ledger"]) == encode(expected))


def queue(site, driver, client, launch):
    issued = [site.case("inbox", seed) for seed in JOBS]
    rows = [base(case, driver) for case, _ in issued]
    first, url = issued[0]
    first.html = queue_page(rows)
    rows[0]["document"] = sha(first.html)
    launch["jobs"] = rows
    launch["healthChecks"] = []
    for index, row in enumerate(rows):
        if index and index % 25 == 0:
            launch["healthChecks"].append(thermal())
        _, steps, expected, _ = plan("inbox", row["seed"], url)
        expected[0] += " / " + expected[1]
        opening = [goto(url) if index == 0 else click("next"), check("ready", expected[0])]
        start = time.perf_counter_ns()
        row["open"] = dispatch(client, opening, FIELDS, row["case"] + "-open", index == 0)
        row["openMs"] = elapsed(start)
        if row["open"].get("texts") == expected:
            row["act"] = dispatch(client, steps, FINAL, row["case"] + "-act")
        row["totalMs"] = elapsed(start)
        row["memory"] = sample(client.proc, driver)
        # No advancing after uncertain writes. A separate log is issued upfront for every item.
        if not queued_ok(row):
            row["diagnostic"] = client.texts(FIELDS + FINAL)[0]
            print("Stopped queue", driver, index, row["diagnostic"], flush=True)
            break
        if (index + 1) % 25 == 0:
            print("Queue", driver, index + 1, "MiB", round(memory(row), 2), flush=True)


def verify(report, control):
    require(report["complete"] and report["baseline"] == control["id"] and report["sources"] == hashes(),
            "Not the matching study")
    require(report["environment"] == control["environment"], "Different system or binary")
    require([s["driver"] for s in report["panels"]] == list(DRIVERS), "Missing panel process")
    require([s["driver"] for s in report["queues"]] == list(reversed(DRIVERS)), "Missing queue process")
    new = []
    for s in report["panels"]:
        schedule = [(seed, v) for seed in SEEDS for v in VARIANTS]
        for (seed, variant), row in zip(schedule, s["rows"], strict=True):
            require((row["seed"], row["variant"], row["app"], row["driver"]) ==
                    (seed, variant, "stock", s["driver"]), "Wrong panel case")
            doc = instrument(page("stock", fixture("stock", seed)[1]), variant)
            require(sha(doc) == row["document"] and len(row["bounds"]) == 2, "Bad instrument")
            require(row["ledger"]["leaked"] is False, "State leak")
            verify_memory(row)
            if assess(row) == "pass":
                require(row["hit"] and row["hit"][0] == "edit-" + fixture("stock", seed)[1], "Wrong SKU click")
            new.append(row["case"])
    require([r["app"] for r in report["roles"]] == ["shadow", "frame"], "Missing role probes")
    for row in report["roles"] + [report["picker"]]:
        new.append(row["case"])
        require(row["ledger"]["visits"] == 1 and not row["ledger"]["writes"], "Bad gesture")
    require(report["picker"]["result"]["browser"] == BROWSER, "Wrong shell")
    require(report["queueScript"] == sha(queue_source()), "Unexpected React queue")
    for s in report["queues"]:
        rows = s["jobs"]
        require(sha(queue_page(rows)) == rows[0]["document"], "Wrong queue")
        stopped_early = False
        for row, seed in zip(rows, JOBS, strict=True):
            require(row["driver"] == s["driver"] and row["seed"] == seed and row["app"] == "inbox", "Wrong ticket")
            new.append(row["case"])
            if stopped_early:
                require("open" not in row and not row["ledger"]["submitted"] and not row["ledger"]["writes"],
                        "Advanced on error")
                continue
            verify_memory(row)
            require(0 < row["openMs"] <= row["totalMs"] < 35000, "Bad queue time")
            require((seed == JOBS.start) == bool(row["assets"]), "Reloaded the app")
            stopped_early = not queued_ok(row)
    require(len(set(new)) == len(new) == report["issued"], "Duplicate or missing backend case")


def summary(report):
    for s in report["panels"]:
        print(s["driver"], [(r["variant"], assess(r), r["bounds"], r["hit"]) for r in s["rows"][:3]])
    print("Roles", [(r["app"], r["actual"]) for r in report["roles"]], "picker", report["picker"]["result"])
    for s in report["queues"]:
        good = [r for r in s["jobs"] if "open" in r and queued_ok(r)]
        if len(good) < 2:
            print(s["driver"], "verified", len(good))
            continue
        times = [r["totalMs"] for r in good[1:]]
        print(s["driver"], "verified", len(good), "p50/p95, footprint first 10, last 10, max MiB",
              [round(x, 2) for x in (median(times), p95(times), median(map(memory, good[:10])),
                                     median(map(memory, good[-10:])), max(map(memory, good)))])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    control = read(args.baseline)
    if args.verify:
        with gzip.open(args.output, "rt", encoding="utf-8") as fp:
            report = strict_json(fp.read())
        verify(report, control)
        summary(report)
        return
    signal.signal(signal.SIGTERM, stopped)
    require(not args.output.exists() and args.output.name.endswith(".json.gz"), "Choose an unused recording")
    env = versions()
    require(env == control["environment"], "Changed environment")
    assets = runtime_assets()
    require(all(sha(v) == control["assets"][k] for k, v in assets.items()), "Changed production inputs")
    key = secrets.token_hex(8)
    scratch = Path(tempfile.mkdtemp(prefix="flesh-apps-" + key + "-", dir="/private/tmp"))
    print("Scratch", scratch, flush=True)
    report = dict(id=key, baseline=control["id"], started=now(), environment=env, sources=hashes(),
                  complete=False, panels=[], roles=[], queues=[])
    with args.output.open("xb") as output:
        try:
            with serve(assets) as site:
                for driver in DRIVERS:
                    with browser(driver, site.origin, key, scratch) as (client, launch):
                        report["panels"].append(launch)
                        launch["rows"] = []
                        for seed in SEEDS:
                            for variant in VARIANTS:
                                row = scroll(site, driver, client, seed, variant)
                                launch["rows"].append(row)
                                print("Inventory", driver, seed, variant, assess(row), row["bounds"], flush=True)
                        if driver == "flesh":
                            report["roles"] = [role(site, client, k) for k in ("shadow", "frame")]
                thermal()
                report["picker"] = picker(site, scratch)
                # Change only the app entry point. The browser process, page and React root survive all 100 jobs.
                site.assets["inbox.js"] = queue_source()
                report["queueScript"] = sha(site.assets["inbox.js"])
                for driver in reversed(DRIVERS):
                    with browser(driver, site.origin, key, scratch) as (client, launch):
                        report["queues"].append(launch)
                        queue(site, driver, client, launch)
            require(site.errors == 0, "Server failure")
            report.update(issued=len(site.cases), ended=now(), complete=True, health=thermal())
            verify(report, control)
        finally:
            output.write(gzip.compress(encode(report), compresslevel=6, mtime=0))
    summary(report)


if __name__ == "__main__":
    main()
