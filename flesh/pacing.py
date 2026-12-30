"""Measure time to a second click with controlled arrival times on a local, non-writing page."""
import argparse
import gzip
import json
from pathlib import Path
import subprocess
import time

from benchmark import normal, save
from build import OUTPUT, sha, source_id
from client import instance, process_sample
from fixture import require, serve, strict_json
from verify import check_rss, digest, matches, q
from workloads import ASSIGN, INPUTS, READY

GAPS = (0, 4, 8, 12, 20)
TARGETS = ('[data-site="River Bend"]', "#confirm")


def order():
    for cycle in range(10):
        i = cycle % len(GAPS)
        yield from GAPS[i:] + GAPS[:i]


def measure():
    normal()
    version = subprocess.check_output([OUTPUT, "--version"], text=True, timeout=4).strip()
    require(version.endswith(" " + source_id() + " grouped"), "Use the current grouped build")
    binary = sha(OUTPUT)
    rows = []
    with serve() as site, instance(site.origin, "pacing") as (client, _):
        site.page = ASSIGN.read_bytes()
        client.initialize()
        for delay in order():
            normal()
            url, ledger = site.issue(None)
            # Page opening, including first load, happens outside the clock.
            opening = client.send([dict(op="goto", url=url)], "none", reset=True, selectors=["output"])
            require(opening["ok"] and opening["texts"] == ["Choose a site"], "Unexpected initial state")
            start = time.perf_counter_ns()
            first = client.send([dict(op="click", selector=TARGETS[0])], "none", selectors=["output"])
            after_first = time.perf_counter_ns()
            first_request = client.sent
            require(first["ok"] and first["texts"] == ["Selected River Bend"], "Incorrect selection")
            # This is the only imposed delay. It is included in the two-click total.
            if delay:
                time.sleep(delay / 1000)
            before_second = time.perf_counter_ns()
            second = client.send([dict(op="click", selector=TARGETS[1])], "none", selectors=["output"])
            end = time.perf_counter_ns()
            require(second["ok"] and second["texts"] == [READY], "Incorrect confirmation")
            rows.append(dict(delay=delay, ledger=ledger, calls=[[first_request, first["wire"]],
                                                               [client.sent, second["wire"]]],
                             first=after_first - start, gap=before_second - after_first,
                             second=end - before_second, total=end - start))
        sample = process_sample(client.proc)
    require(binary == sha(OUTPUT), "Executable changed")
    return dict(rows=rows, source=source_id(), binary=binary, harness=sha(Path(__file__)),
                sample=sample, fixture=sha(ASSIGN))


def verify(data):
    require(data["fixture"] == INPUTS[ASSIGN] and digest(data["binary"]) and digest(data["source"]), "Inputs")
    check_rss(data["sample"])
    seen = set()
    groups = {delay: [] for delay in GAPS}
    for idx, (delay, row) in enumerate(zip(order(), data["rows"], strict=True)):
        ledger = row["ledger"]
        key = ledger["caseId"]
        require(digest(key) and key not in seen and ledger["visits"] == 1 and ledger["cookie"] is False
                and ledger["reads"] == 0 and ledger["submitted"] == ledger["writes"] == [], "Unexpected request")
        seen.add(key)
        require(row["delay"] == delay and all(type(row[k]) is int and row[k] > 0 for k in ("first", "gap", "second"))
                and row["gap"] >= delay * 1_000_000 and row["total"] == row["first"] + row["gap"] + row["second"],
                "Inconsistent timing")
        for j, ((raw, wire), target) in enumerate(zip(row["calls"], TARGETS, strict=True)):
            seq = f"{5 + 3 * idx + j:06}"
            args = dict(actions=[dict(op="click", selector=target)], reset=False, observe="none", selectors=["output"])
            require(matches(raw, dict(jsonrpc="2.0", id=seq, method="tools/call",
                                      params=dict(name="flesh_step", arguments=args))), "Unexpected click")
            reply = strict_json(wire)
            content, = reply["result"]["content"]
            body = strict_json(content["text"])
            require(reply["id"] == seq and reply["jsonrpc"] == "2.0" and reply["result"]["isError"] is False
                    and body["ok"] is True and body["completed"] == 1 and body["observation"] is None
                    and body["texts"] == [["Selected River Bend"], [READY]][j]
                    and 0 < body["elapsedUs"] * 1000 <= row[("first", "second")[j]], "Unexpected result")
        groups[delay].append(row)
    return {delay: {k: round(q(r[k] for r in group) / 1e6, 3) for k in ("first", "gap", "second", "total")}
            for delay, group in groups.items()}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("task", choices=("run", "verify"))
    cli.add_argument("path", type=Path)
    args = cli.parse_args()
    require(sha(ASSIGN) == INPUTS[ASSIGN], "Check assignment fixture")
    if args.task == "run":
        require(not args.path.exists() and not args.path.is_symlink()
                and args.path.name.endswith(".json.gz"), "Use a new evidence path")
        save(args.path, measure())
    with gzip.open(args.path, "rt", encoding="utf8") as stream:
        data = strict_json(stream.read())
    print("Two-click medians in ms", json.dumps(verify(data), sort_keys=True))
    print("Current harness", data["harness"] == sha(Path(__file__)),
          "current build", OUTPUT.is_file() and data["binary"] == sha(OUTPUT) and data["source"] == source_id())
