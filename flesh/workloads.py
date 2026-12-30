"""Independent local workloads for the native driver. No navigation is replayed by verify."""
import argparse
import base64
import gzip
import hashlib
import json
from pathlib import Path
import runpy
import signal
import subprocess
import sys
import time

from benchmark import normal, save
from build import BROWSER_VERSION, OUTPUT, PROFILES, ROOT, sha, source_id
from client import elapsed, instance, process_sample
from fixture import require, serve, strict_json
from verify import check_rss, digest, matches, positive, q

GRID = ROOT / "benchmarks/driver-lab"
ASSIGN = ROOT / "benchmarks/assignment/dispatch.html"
DEMO = ROOT / "agent_browser/example.html"
IMAGE = ROOT / "evidence/checkout/0-0-chromium-6.png"
INPUTS = {
    GRID / "fixture.html": "fc0fd40ae08d22f6fb41ad903c6c0df91ff1a90698441b0a44073d0d2b22ee35",
    GRID / "benchmark.py": "33176fdd0b702e657ab50356e67dee48581bfcca71daf5593eff9169e2582a6c",
    ASSIGN: "01b7d105a48276b2c1588f7b1740d5af9e23052a7b6c116c54e8163c33d9228d",
    DEMO: "a07171b3280c4b4438e720b5dc013714c54abc1ba497e96cc7e63d6fd0d1edf4",
    IMAGE: "3723be204806e45a039014558e9dbccbf9a4564a2bf46fce2b4aa1dcb2408783",
}
READY = "Assigned to River Bend"


def inputs():
    for path, expected in INPUTS.items():
        require(path.resolve() == path and sha(path) == expected, f"Review changed input {path}")
    return {str(p.relative_to(ROOT)): h for p, h in INPUTS.items()}


def grid_order():
    for block in range(4):
        for slow in (False, True):
            # Keep request order, fixture seed and artificial delay matched.
            for batched in ([True, False] if (block + slow) % 2 else [False, True]):
                yield block, slow, batched


def samples(block, slow):
    # Import the original pure request generator. Its command line driver never runs.
    request = runpy.run_path(str(GRID / "benchmark.py"))["request"]
    for task, count in (("sparse", 2), ("dense", 1), ("spa", 2 if slow else 12)):
        for i in range(count):
            query, answer = request(task, block, i)
            yield task, query["version"], [f"#k{k}" for k in query["keys"]], answer


def grid():
    sessions = []
    with serve() as site, instance(site.origin, "grid") as (client, _):
        client.initialize()
        for block, slow, batched in grid_order():
            normal()
            site.page = ((GRID / "fixture.html").read_text().replace("__SEED__", str(351 + 41 * block))
                         .replace("__STRESS__", "true" if slow else "false").encode())
            url, ledger = site.issue(None)
            first = client.send([dict(op="goto", url=url),
                                 dict(op="expectVisible", selector='#grid[data-version="0"]')], "none", reset=True)
            require(first["ok"], f"Grid did not load: {first.get('error')}")
            rows = []
            for task, version, keys, expected in samples(block, slow):
                actions = [dict(op="click", selector="#step"),
                           dict(op="expectVisible", selector=f'#grid[data-version="{version}"]')]
                start = time.perf_counter_ns()
                calls = []
                if version:
                    result = client.send(actions, "none", selectors=keys if batched else None)
                    require(result["ok"], f"Grid transition failed: {result.get('error')}")
                    calls.append([client.sent, client.wire])
                if version and batched:
                    values = result["texts"]
                else:
                    values, _ = client.texts(keys)
                    calls.append([client.sent, client.wire])
                duration = elapsed(start)
                require(values == expected, "Wrong key, stale value or missing null")
                rows.append(dict(task=task, ms=duration, calls=calls))
            require(ledger["visits"] == 1 and not ledger["submitted"], "Unexpected request")
            sessions.append(dict(block=block, slow=slow, batched=batched, rows=rows,
                                 sample=process_sample(client.proc)))
    return sessions


def verify_grid(data):
    results = {}
    pairs = {}
    cells = missing = 0
    for session, (block, slow, batched) in zip(data, grid_order(), strict=True):
        require(session["block"] == block and session["slow"] is slow and session["batched"] is batched,
                "Unexpected grid order")
        check_rss(session["sample"])
        for row, (task, version, keys, expected) in zip(session["rows"], samples(block, slow), strict=True):
            count = 2 if version and not batched else 1
            require(len(row["calls"]) == count and positive(row["ms"]) and row["task"] == task, "Bad grid sample")
            size = 0
            for i, (sent, wire) in enumerate(row["calls"]):
                call = strict_json(sent)
                response = strict_json(wire)
                size += len(sent.encode()) + len(wire.encode()) + 2
                require(response["id"] == call["id"] and call["method"] == "tools/call", "Bad call")
                result = response["result"]
                content, = result["content"]
                payload = strict_json(content["text"])
                require(payload["ok"] is True and result["isError"] is False, "Failed grid call")
                if i == 0 and version:
                    actions = [dict(op="click", selector="#step"),
                               dict(op="expectVisible", selector=f'#grid[data-version="{version}"]')]
                    args = dict(actions=actions, reset=False, observe="none")
                    if batched:
                        args["selectors"] = keys
                    require(call["params"] == dict(name="flesh_step", arguments=args)
                            and payload["completed"] == 2 and payload["observation"] is None, "Wrong transition")
                else:
                    require(call["params"] == dict(name="flesh_read", arguments={"selectors": keys}), "Wrong read")
                if i == count - 1:
                    require(payload["texts"] == expected, "Values differ from independent fixture oracle")
                    cells += len(expected)
                    missing += expected.count(None)
            name = task if not version else ("delayed" if slow else "spa") + ("-batch" if batched else "-split")
            results.setdefault(name, []).append((row["ms"], size))
            if version:
                pairs.setdefault((block, slow, version), {})[batched] = row["ms"]
    summary = {name: dict(n=len(rows), medianMs=q(x for x, _ in rows), p95Ms=q((x for x, _ in rows), .95),
                          medianBytes=q(size for _, size in rows)) for name, rows in results.items()}
    summary.update(values=cells, nulls=missing, transitions=2 * len(pairs),
                   batchFaster=sum(v[True] < v[False] for v in pairs.values()))
    return summary


def longevity():
    records = []
    with serve() as site, instance(site.origin, "longevity") as (client, _):
        client.initialize()
        site.page = ASSIGN.read_bytes()
        for i in range(100):
            normal()
            url, ledger = site.issue(None)
            steps = [dict(op="goto", url=url), dict(op="expectText", selector="output", value="Choose a site"),
                     dict(op="click", selector='[data-site="River Bend"]'),
                     dict(op="expectText", selector="output", value="Selected River Bend"),
                     dict(op="click", role="button", name="Confirm"),
                     dict(op="expectText", selector="output", value=READY)]
            start = time.perf_counter_ns()
            answer = client.send(steps, "full", reset=True, selectors=["output"], operation_id=f"assign-{i}")
            ms = elapsed(start)
            require(answer["ok"] and answer["texts"] == [READY] and ledger["visits"] == 1
                    and not ledger["submitted"], "Incorrect assignment")
            records.append(dict(case=ledger["caseId"], ms=ms, sample=process_sample(client.proc), reply=client.wire))
    return records


def verify_longevity(rows):
    require(len(rows) == len({r["case"] for r in rows}) == 100, "Missing or repeated visit")
    peak = 0
    seen = set()
    for i, row in enumerate(rows):
        call = strict_json(row["reply"])
        result = call["result"]
        content, = result["content"]
        reply = strict_json(content["text"])
        require(call["id"] == f"{4 + i:06}" and result["isError"] is False and reply["ok"] is True
                and reply["completed"] == 6 and reply["texts"] == [READY] and positive(row["ms"]),
                "Assignment verification failed")
        obs = reply["observation"]
        require(obs["kind"] == "full" and obs["revision"] == 1 and obs["page"]["truncated"] is False,
                "Reset kept old observations")
        controls = obs["page"]["elements"]
        require([c["name"] for c in controls] == ["Field assignments", "Choose", "Choose", "Choose", "Confirm"],
                "Wrong assignment page")
        current = {c["ref"] for c in controls}
        require(len(current) == 5 and current.isdisjoint(seen), "Recycled element after reset")
        seen.update(current)
        check_rss(row["sample"])
        require(peak <= row["sample"]["peakFootprint"], "Lifetime peak decreased")
        peak = row["sample"]["peakFootprint"]
    def window(chunk):
        return dict(footprintMiB=q(r["sample"]["footprint"] for r in chunk) / 1024,
                    rssMiB=q(r["sample"]["flesh"] for r in chunk) / 1024, ms=q(r["ms"] for r in chunk))
    return dict(visits=len(rows), firstTen=window(rows[:10]), lastTen=window(rows[-10:]), peakMiB=peak / 1024)


def checkout():
    # Only this workload uses the original Python example server and Pillow.
    sys.path.insert(0, str(ROOT))
    from agent_browser.run import example
    with example() as (plan, ledger):
        address = plan["url"]
        with instance(address.removesuffix("/"), "checkout", "960x600") as (client, _):
            client.initialize()
            steps = [dict(op="goto", url=address)]
            for item in plan["steps"][:-1]:
                if "expect" in item:
                    steps.append(dict(op="expectText", selector=item["expect"], value=item["text"]))
                else:
                    steps.append(dict(op="click", selector=item["click"]))
            require(plan["steps"][-1] == {"screenshot": True}, "Review checkout plan")
            # This server is disposable. Never retry a failed action or capture.
            answer = client.send(steps, "none", selectors=["#state"], operation_id="checkout")
            require(answer["ok"] and ledger == {"record": b"River Bend"}, "Inspect server outcome, do not replay")
            capture, _ = client.request("tools/call", dict(name="flesh_screenshot", arguments={}))
            require(capture["isError"] is False, "Cannot capture checkout")
            image, = capture["content"]
            require(image["type"] == "image" and image["mimeType"] == "image/png", "Not a PNG")
            sample = process_sample(client.proc)
    require("playwright" not in sys.modules, "Unexpected Playwright dependency")
    return dict(ledger=ledger["record"].decode(), receipt=answer["wire"], sample=sample, image=image["data"])


def verify_checkout(record):
    sys.path.insert(0, str(ROOT))
    from agent_browser.run import visual
    check_rss(record["sample"])
    result = strict_json(record["receipt"])["result"]
    content, = result["content"]
    answer = strict_json(content["text"])
    require(result["isError"] is False and answer["ok"] is True and answer["completed"] == 6
            and answer["texts"] == ["Saved River Bend"] and record["ledger"] == "River Bend",
            "Wrong checkout")
    png = base64.b64decode(record["image"], validate=True)
    exact = visual(IMAGE.read_bytes(), png, 0, 0)
    return dict(record=record["ledger"], pixelsDifferent=exact["pixels"], fractionDifferent=exact["fraction"],
                size=[960, 600], pngSHA256=hashlib.sha256(png).hexdigest())


# Keep the original assignment fixture and its control untouched. For this
# separate study add a server ledger and mutate the same element mid-gesture.
RACES = ("control", "mouseover", "pointerdown", "mousedown", "focus", "pointerup",
         "mouseup", "duplicate", "overlay", "move", "second-click")
RACE_FIELDS = ["#event", "#clicked", "#tail", "#settled", "main output", "#witness"]
TARGET = '[data-site="River Bend"]'


def race_page(case):
    source = ASSIGN.read_text()
    require(source.count("default-src 'none';") == 1 and source.count("</script>") == 1, "Unexpected assignment")
    source = source.replace("default-src 'none';", "default-src 'none'; connect-src 'self';")
    script = """
    const mode = CASE, chosen = document.querySelector('[data-site="River Bend"]');
    const logField = name => {
        const n = document.createElement('div');
        n.id = name; n.textContent = '-'; document.body.appendChild(n);
        return n;
    };
    const signal = logField('event'), clicked = logField('clicked'), witness = logField('witness'),
          tail = logField('tail'), settled = logField('settled');
    const writes = [];
    function commit(e, name) {
        const body = (e.isTrusted ? '' : 'untrusted ') + name;
        writes.push(fetch('write', {method: 'POST', body: body}).then(
            r => {if (r.status !== 201) throw Error('no commit');}));
    }
    for (const b of document.querySelectorAll('[data-site]')) {
        b.addEventListener('click', e => {
            clicked.textContent += '|' + b.dataset.site;
            commit(e, b.dataset.site);
        });
    }
    document.querySelector('#confirm').addEventListener('click', e => {
        tail.textContent = 'ran'; commit(e, 'tail');
    });
    const when = (mode === 'control' || mode === 'second-click') ? 'click'
        : ['duplicate','overlay','move'].includes(mode) ? 'mousedown' : mode;
    chosen.addEventListener(when, e => {
        signal.textContent = e.isTrusted ? e.type : 'untrusted';
        if (mode === 'duplicate') document.querySelector('[data-site="Oak Grove"]').dataset.site = 'River Bend';
        else if (mode === 'overlay') document.querySelector('#glass').hidden = false;
        else if (mode === 'move') document.querySelector('main').appendChild(chosen.parentNode);
        else if (mode !== 'control') chosen.dataset.site = 'Other site';
        // A failure alone cannot prove that the intended list mutation occurred.
        witness.textContent = [chosen.dataset.site,
            document.querySelectorAll('[data-site="River Bend"]').length,
            +document.querySelector('#glass').hasAttribute('hidden'),
            +(chosen.parentNode === document.querySelector('main').lastElementChild)].join('|');
        setTimeout(() => Promise.all(writes).then(() => settled.textContent = 'done'), 0);
    }, {once:true});
    """.replace("CASE", json.dumps(case))
    return source.replace("</script>", script + "</script>").encode()


def race_actions(case):
    steps = [dict(op="dblclick" if case == "second-click" else "click", selector=TARGET)]
    if case != "control":
        steps.append(dict(op="click", selector="#confirm"))
    return steps


def races(rows):
    with serve() as site, instance(site.origin, "races") as (client, _):
        client.initialize()
        for case in RACES:
            normal()
            site.page = race_page(case)
            url, ledger = site.issue(None)
            row = dict(case=case, fixture=hashlib.sha256(site.page).hexdigest(), ledger=ledger)
            rows.append(row)
            opened = client.send([dict(op="goto", url=url), dict(op="expectVisible", selector=TARGET)],
                                 "full", reset=True)
            require(opened["ok"], f"Missing target in {case}")
            result = client.send(race_actions(case), "delta", operation_id="row-" + case)
            row.update(request=client.sent, answer=result["wire"])
            # The attempted action may have committed even on a failed first
            # step. Only wait for the event handlers and inspect the record.
            audit = client.send([dict(op="expectText", selector="#settled", value="done")],
                                "full", selectors=RACE_FIELDS)
            row.update(auditRequest=client.sent, audit=audit["wire"])
            verify_race(rows[-1], case)
    return rows


def race_reply(raw, seq):
    message = strict_json(raw)
    require(message["id"] == f"{seq:06}" and message["jsonrpc"] == "2.0"
            and "error" not in message, "Unexpected race response")
    result = message["result"]
    content, = result["content"]
    reply = strict_json(content["text"])
    require(content["type"] == "text" and type(reply["ok"]) is bool
            and result["isError"] is (not reply["ok"]), "Inconsistent receipt")
    return reply


def verify_race(row, case):
    require(row["case"] == case and row["fixture"] == hashlib.sha256(race_page(case)).hexdigest(),
            "Wrong assignment variant")
    seq = 5 + 3 * RACES.index(case)
    reply = race_reply(row["answer"], seq)
    actions = dict(actions=race_actions(case), operationId="row-" + case, observe="delta", reset=False)
    read = dict(actions=[dict(op="expectText", selector="#settled", value="done")],
                observe="full", selectors=RACE_FIELDS, reset=False)
    for key, index, args in (("request", seq, actions), ("auditRequest", seq + 1, read)):
        require(matches(row[key], dict(jsonrpc="2.0", id=f"{index:06}", method="tools/call",
                                      params=dict(name="flesh_step", arguments=args))), "Unexpected dispatch")
    ok = case == "control"
    committed = case in ("control", "second-click")
    require(reply["ok"] is ok and type(reply["completed"]) is int and reply["completed"] == int(ok)
            and (ok or reply["retrySafe"] is False and reply["error"] == "engine action failed"),
            f"Unexpected action result in {case}")
    trigger = "click" if committed else "mousedown" if case in ("duplicate", "overlay", "move") else case
    witness = {"control": "River Bend|1|1|0", "duplicate": "River Bend|2|1|0",
               "overlay": "River Bend|1|0|0", "move": "River Bend|1|1|1"}.get(case, "Other site|0|1|0")
    audit = race_reply(row["audit"], seq + 1)
    require(audit["ok"] and type(audit["completed"]) is int and audit["completed"] == 1
            and audit["observation"]["kind"] == "full"
            and audit["texts"] == [trigger, "-|River Bend" if committed else "-", "-", "done",
                                    "Selected River Bend" if committed else "Choose a site", witness],
            f"Missing trigger or incorrect click in {case}")
    ledger = row["ledger"]
    require(digest(ledger["caseId"]) and ledger["fault"] is None and ledger["cookie"] is False
            and type(ledger["visits"]) is int and ledger["visits"] == 1
            and type(ledger["reads"]) is int and ledger["reads"] == 0
            and ledger["submitted"] == ledger["writes"] == (["River Bend"] if committed else []),
            f"Unintended or missing write in {case}")


def verify_races(rows):
    require(len(rows) == len({r["ledger"]["caseId"] for r in rows}) == len(RACES), "Missing case or reused ledger")
    for case, row in zip(RACES, rows, strict=True):
        verify_race(row, case)
    return dict(controls=1, interrupted=len(rows) - 1, earlyCommits=1, unintendedWrites=0, tailClicks=0)


TASKS = {"grid": (grid, verify_grid), "longevity": (longevity, verify_longevity),
         "checkout": (checkout, verify_checkout), "races": (races, verify_races)}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode", choices=[*TASKS, "verify"])
    cli.add_argument("evidence", type=Path)
    args = cli.parse_args()
    path = args.evidence
    fixtures = inputs()
    if args.mode != "verify":
        require(not path.exists() and not path.is_symlink() and path.name.endswith(".json.gz"), "Use a new path")
        normal()
        version = subprocess.check_output([OUTPUT, "--version"], text=True, timeout=5).strip()
        profile = version.split()[-1]
        require(profile in PROFILES and version == f"flesh 0.1.0 (Blood Browser {BROWSER_VERSION}) {source_id()} {profile}",
                "Stale executable")
        digest = sha(OUTPUT)
        data = dict(task=args.mode, fixtures=fixtures, version=version, binary=digest, harness=sha(Path(__file__)))
        if args.mode == "races":
            partial = path.with_name(path.name.removesuffix(".json.gz") + ".partial.json.gz")
            require(not partial.exists() and not partial.is_symlink(), "Retain the interrupted run")
            data["records"] = []

            def stop(*_):
                raise InterruptedError("Workload interrupted")

            previous = signal.signal(signal.SIGTERM, stop)
            try:
                races(data["records"])
                verify_races(data["records"])
            except BaseException:
                save(partial, dict(incomplete=True, **data))
                raise
            finally:
                signal.signal(signal.SIGTERM, previous)
        else:
            data["records"] = TASKS[args.mode][0]()
        require(sha(OUTPUT) == digest and fixtures == inputs(), "Inputs changed")
        save(path, data)
    with gzip.open(path, "rt", encoding="utf-8") as f:
        saved = strict_json(f.read())
    require(not saved.get("incomplete") and saved["fixtures"] == fixtures
            and saved["task"] in TASKS, "Incomplete or unknown experiment")
    result = TASKS[saved["task"]][1](saved["records"])
    print(saved["task"], json.dumps(result, sort_keys=True))
    print("Matches current harness", saved["harness"] == sha(Path(__file__)))
    if OUTPUT.is_file():
        print("Matches current executable", saved["binary"] == sha(OUTPUT))


if __name__ == "__main__":
    main()
