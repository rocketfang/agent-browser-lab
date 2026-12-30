"""Independently check raw MCP observations, call boundaries and fixture ledgers."""
import json
import math

from build import BROWSER_REV, DRIVER_REV, PROFILES
from fixture import EXPECTED, FIXTURE, TITLE, require, strict_json

MODES = ("step-full", "step-delta", "batch-delta", "batch-none", "batch-full")
FAULTS = ("wrong", "duplicate", "partial", "stale")
CHOICE = "Choose River Bend"


def order():
    for block in range(4):
        for visit in range(5):
            k = (block + visit) % 5
            for mode in MODES[k:] + MODES[:k]:
                yield block, visit, mode


def unique(keys):
    require(type(keys) is list and all(type(key) is str and key for key in keys)
            and len(set(keys)) == len(keys), "Invalid references")


def apply(previous, observation):
    revision = observation["revision"]
    require(type(revision) is int and revision > 0, "Invalid revision")
    if observation["kind"] == "full":
        require(set(observation) == {"kind", "revision", "page"}, "Mixed full and delta")
        page = observation["page"]
    else:
        require(observation["kind"] == "delta" and previous and type(observation.get("base")) is int
                and previous[0] == observation["base"] == revision - 1, "Delta baseline lost")
        require(set(observation) <= {"kind", "revision", "base", "order", "removed", "upsert", "title", "truncated"},
                "Unknown delta field")
        page = dict(previous[1])
        items = {item["ref"]: item for item in page["elements"]}
        removed = observation.get("removed", [])
        upsert = observation.get("upsert", [])
        require(type(upsert) is list, "Malformed changes")
        unique(removed)
        unique([item["ref"] for item in upsert])
        for key in removed:
            require(key in items, "Unknown removal")
            del items[key]
        for item in upsert:
            key = item["ref"]
            require(key not in removed and (key in items or "order" in observation), "Ambiguous update")
            items[key] = item
        keys = observation.get("order", list(items))
        unique(keys)
        require(set(keys) == set(items), "Incomplete order")
        page["elements"] = [items[key] for key in keys]
        for key in ("title", "truncated"):
            if key in observation:
                page[key] = observation[key]
    require(set(page) == {"title", "truncated", "elements"} and page["title"] == TITLE
            and page["truncated"] is False and type(page["elements"]) is list, "Unexpected click or incomplete page")
    unique([item["ref"] for item in page["elements"]])
    require(all(type(item["role"]) is str and type(item["name"]) is str
                and set(item) <= {"ref", "name", "role", "checked", "disabled"}
                and type(item.get("disabled", False)) is bool and type(item.get("checked", False)) is bool
                for item in page["elements"]),
            "Invalid public element")
    return revision, page


def button(state, name):
    matches = [(i, e["ref"]) for i, e in enumerate(state[1]["elements"])
               if e["role"] == "button" and e["name"] == name]
    require(len(matches) == 1, f"Missing or ambiguous {name}")
    return matches[0]


def confirm_button(state, label, disabled):
    index, ref = button(state, label)
    require(state[1]["elements"][index].get("disabled", False) is disabled,
            "Unexpected confirmation button state")
    return ref


def check_fixture(state, initial, *, moved=False, replaced=False, selected=False, submitted=False, committed=False):
    """Account for every visible control, including nodes the driver never targets."""
    other = [f"Other site {i}" for i in range(16)]
    labels = ["Field assignments", "Selected" if selected else CHOICE,
              "Confirmed" if committed else "Confirm", "Move row", "Replace row", *other]
    refs = [e["ref"] for e in initial["elements"]]
    if moved:
        labels[1], labels[2] = labels[2], labels[1]
        refs[1], refs[2] = refs[2], refs[1]
    elements = state[1]["elements"]
    require(len(elements) == len(labels) == len(refs), "Missing or extra control")
    for index, (label, ref, item) in enumerate(zip(labels, refs, elements, strict=True)):
        expected = dict(role="button" if index else "heading", name=label, ref=ref)
        if label in ("Confirm", "Confirmed") and (not selected or submitted or committed):
            expected["disabled"] = True
        if replaced and label == CHOICE:
            require(item["ref"] not in refs, "Replacement reused the reference")
            expected["ref"] = item["ref"]
        require(item == expected, "Changed control, reference or document order")


def positive(value):
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def digest(value):
    return type(value) is str and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def check_rss(sample):
    require(type(sample["children"]) is int and sample["children"] == 0 and
            positive(sample["flesh"]) and positive(sample["harness"]),
            "Unexpected runtime process tree")
    require(positive(sample["footprint"]) and positive(sample["peakFootprint"])
            and sample["peakFootprint"] >= sample["footprint"], "Invalid process footprint")


def matches(raw, expected):
    # Python's native equality would accept true for 1 and false for 0.
    return json.dumps(strict_json(raw), sort_keys=True) == json.dumps(expected, sort_keys=True)


def check_wire(reply, operation):
    raw = reply["wire"]
    require(type(raw) is str and "\n" not in raw and len(raw.encode("utf-8")) + 1 == reply["bytes"],
            "Incorrect MCP byte count")
    rpc = strict_json(raw)
    require(rpc["jsonrpc"] == "2.0" and "error" not in rpc and type(rpc["id"]) is str
            and len(rpc["id"]) == 6 and rpc["id"].isascii() and rpc["id"].isdigit(), "Unexpected JSON-RPC response")
    result = rpc["result"]
    content, = result["content"]
    require(content["type"] == "text" and result["isError"] is (not reply["ok"]), "Invalid MCP result")
    request = reply["request"]
    expected_params = dict(name="flesh_step", arguments=dict(actions=reply["actions"], observe=reply["observe"],
                                                              reset=False, operationId=operation))
    require("\n" not in request and matches(request, dict(jsonrpc="2.0", id=rpc["id"],
                                                        method="tools/call", params=expected_params)),
            "Request differs from recorded actions or operation identity")
    expected = {k: v for k, v in reply.items() if k not in {"sent", "request", "actions", "observe", "bytes", "wire"}}
    require(matches(content["text"], expected), "Receipt differs from wire response")
    return int(rpc["id"])


def check_trial(row, fault=None, first_id=None):
    mode = row["arm"]
    require(mode in MODES and row["fault"] == fault, "Wrong arm or fault")
    require(row["cookie"] is False and type(row["visits"]) is int and row["visits"] == 1, "Fresh context failed")
    require(positive(row["actionMs"]) and positive(row["openMs"]), "Invalid timing")
    require(row["initial"]["kind"] == "full" and row["initial"]["revision"] == 1, "Missing initial observation")
    state = apply(None, row["initial"])
    initial = state[1]
    check_fixture(state, initial)
    choice = button(state, CHOICE)
    confirm = confirm_button(state, "Confirm", True)
    if fault == "stale":
        state = apply(state, row["moved"])
        require(row["moved"]["kind"] == "delta" and state[0] == 2
                and row["moveAudit"]["revision"] == 3, "Unexpected move revision")
        position, key = button(state, CHOICE)
        require(position > choice[0] and key == choice[1], "Identity lost on reorder")
        check_fixture(state, initial, moved=True)
        require(apply(None, row["moveAudit"])[1] == state[1], "Move reconstruction failed")
        state = apply(None, row["moveAudit"])
        require(row["pinned"] == key, "Did not use the original reference")

    # Wrong and duplicate return a false UI success. Partial fails AFTER a
    # confirmed commit. Stale must never hit the replacement or trailing decoy.
    success = fault not in ("partial", "stale")
    count = 1 if fault == "stale" else 4
    length = {"stale": 3, "partial": 6}.get(fault, 4)
    tail = {"op": "click", "selector": "#others button:first-child"}
    plan = [
        {"op": "click", "selector": "#choose"},
        {"op": "expectText", "selector": "#state", "value": "Selected River Bend"},
        {"op": "click", "selector": "#save"},
        {"op": "expectText", "selector": "#state", "value": "Saved River Bend"},
    ]
    if fault == "partial":
        plan.extend([{"op": "click", "selector": "#missing"}, tail])
    elif fault == "stale":
        plan = [{"op": "click", "selector": "#replace"}, {"op": "click", "ref": choice[1]}, tail]
    split = mode.startswith("step-")
    expected_calls = (count + int(not success)) if split else 1
    observe = mode.split("-")[1]
    require(len(row["trace"]) == expected_calls, "Wrong call count or replay")
    previous_id = None if first_id is None else first_id - 1
    for i, reply in enumerate(row["trace"]):
        current_id = check_wire(reply, f"{row['caseId']}-{i}")
        require(previous_id is None or current_id == previous_id + 1, "Unexpected intervening request")
        previous_id = current_id
        ok = success or i < expected_calls - 1
        require(type(reply["sent"]) is int and reply["sent"] == (1 if split else length) and reply["observe"] == observe,
                "Wrong request grouping")
        require(reply["actions"] == ([plan[i]] if split else plan), "Wrong or replayed actions")
        require(reply["ok"] is ok and type(reply["completed"]) is int and
                reply["completed"] == (int(ok) if split else count), "Wrong completion prefix")
        require(type(reply["bytes"]) is int and reply["bytes"] > 0, "Missing wire byte count")
        obs = reply.get("observation")
        if ok:
            require(type(reply["elapsedUs"]) is int and reply["elapsedUs"] >= 0, "Invalid engine time")
            require("error" not in reply and "retrySafe" not in reply, "Contradictory success")
        if not ok:
            require(reply.get("retrySafe") is False and obs is None, "Unsafe partial receipt")
            if fault == "stale":
                require(reply["error"] == "stale reference", "Failed for a different reason")
            if fault == "partial":
                require(reply["error"] == "target or expected text not found", "Unexpected partial failure")
        elif observe == "none":
            require(obs is None, "Unexpected observation")
        else:
            # This fixture always has room for a smaller delta. A silent
            # fallback to full would invalidate its byte comparison.
            require(obs["kind"] == observe and obs["revision"] == state[0] + 1,
                    "Wrong observation kind or revision")
            state = apply(state, obs)
            if fault == "stale":
                check_fixture(state, initial, moved=True, replaced=True)
            else:
                # The first snapshot after clicking Save can precede the
                # asynchronous read. The text assertion must settle it.
                done = not split or i >= 3 or (i == 2 and any(
                    item["name"] == "Confirmed" for item in state[1]["elements"]))
                check_fixture(state, initial, selected=True, submitted=i == 2, committed=done)
            if split and i < 2 and fault != "stale":
                require(button(state, "Selected")[1] == choice[1] and
                        confirm_button(state, "Confirm", False) == confirm, "Lost selection or identity")
    # The client timer encloses the server work, rounded to a microsecond.
    require(sum(t.get("elapsedUs", 0) for t in row["trace"]) <= round(row["actionMs"] * 1000) + 1,
            "Engine time exceeds round trip")
    audit = apply(None, row["audit"])
    require(audit[0] == (state[0] + 1 if success else 1), "Unexpected audit revision")
    if observe != "none" and (success or split):
        require(state[1] == audit[1], "Reconstructed page differs from fresh full snapshot")
    if fault == "stale":
        check_fixture(audit, initial, moved=True, replaced=True)
        require(button(audit, CHOICE)[1] != choice[1], "Replacement reused the reference")
        require(confirm_button(audit, "Confirm", True) == confirm, "Unexpected replacement effect")
    else:
        check_fixture(audit, initial, selected=True, committed=True)
        require(button(audit, "Selected")[1] == choice[1] and
                confirm_button(audit, "Confirmed", True) == confirm, "Lost final state or identity")
    require(row["submitted"] == ([] if fault == "stale" else [EXPECTED]), "Wrong or repeated submission")
    writes = {"stale": [], "wrong": ["Other site"], "duplicate": [EXPECTED, EXPECTED]}.get(fault, [EXPECTED])
    require(row["writes"] == writes and type(row["reads"]) is int and row["reads"] == int(fault != "stale"),
            "Wrong ledger")
    accepted = row["trace"][-1]["ok"] and count == 4 and row["writes"] == [EXPECTED] and row["reads"] == 1
    require(accepted == (fault is None), "False acceptance or rejection")
    return previous_id


def verify(data):
    require("incomplete" not in data, "Cannot verify a partial experiment")
    require(type(data["version"]) is int and data["version"] == 4 and data["platform"] == "darwin-arm64"
            and type(data["blocks"]) is int and data["blocks"] == 4,
            "Unknown experiment")
    require(data["fixture"] == FIXTURE and data["engine"] == BROWSER_REV and data["delta"] == DRIVER_REV
            and data["profile"] in PROFILES,
            "Unexpected inputs")
    for field in ("binary", "source", "harness"):
        require(digest(data[field]), "Missing provenance")
    require(len(data["launches"]) == 4, "Missing launch")
    last = []
    for block, launch in enumerate(data["launches"]):
        require(type(launch["block"]) is int and launch["block"] == block and positive(launch["firstSaveMs"])
                and launch["warmup"]["arm"] == "batch-none", "Invalid launch")
        check_rss(launch["rssKiB"])
        check_rss(launch["finalKiB"])
        # Initialization, initialized notification, tool list, then open.
        last.append(check_trial(launch["warmup"], first_id=5))
    require(len(data["rows"]) == 100 and len(data["probes"]) == 20, "Wrong sample count")
    ids = [entry["caseId"] for entry in data["rows"] + data["probes"]]
    ids.extend(launch["warmup"]["caseId"] for launch in data["launches"])
    require(all(map(digest, ids)) and len(set(ids)) == 124, "Missing or repeated fixture ledger")
    peaks = [launch["rssKiB"]["peakFootprint"] for launch in data["launches"]]
    for row, expected in zip(data["rows"], order(), strict=True):
        require(type(row["block"]) is int and type(row["visit"]) is int and
                (row["block"], row["visit"], row["arm"]) == expected, "Missing or reordered visit")
        check_rss(row["rssKiB"])
        block = row["block"]
        require(peaks[block] <= row["rssKiB"]["peakFootprint"], "Process peak decreased")
        peaks[block] = row["rssKiB"]["peakFootprint"]
        # Between measured calls, exactly one full audit and one new open.
        last[block] = check_trial(row, first_id=last[block] + 3)
    for peak, launch in zip(peaks, data["launches"], strict=True):
        require(peak <= launch["finalKiB"]["peakFootprint"], "Final peak decreased")
    required = {(mode, fault) for mode in MODES for fault in FAULTS}
    for row in data["probes"]:
        pair = row["arm"], row["fault"]
        require(pair in required, "Unknown or repeated probe")
        required.remove(pair)
        # Probes follow block zero. Stale probes also move and audit the node.
        gap = 5 if row["fault"] == "stale" else 3
        last[0] = check_trial(row, row["fault"], last[0] + gap)
    require(not required, "Missing fault coverage")

    # A reference may survive reorder within a document. Reset must retire
    # every earlier document reference for the lifetime of that server.
    for block, launch in enumerate(data["launches"]):
        seen = set()
        visits = [launch["warmup"], *(row for row in data["rows"] if row["block"] == block)]
        if block == 0:
            visits.extend(data["probes"])
        for row in visits:
            refs = {item["ref"] for key in ("initial", "audit") for item in row[key]["page"]["elements"]}
            require(seen.isdisjoint(refs), "Recycled reference after reset")
            seen.update(refs)


def q(values, p=0.5):
    sequence = sorted(values)
    return sequence[math.ceil(len(sequence) * p) - 1]


def paired(rows, candidate="batch-delta"):
    """Compare matched visits within the same executable and process."""
    visits = {(r["block"], r["visit"], r["arm"]): r for r in rows}
    results = {}
    for other in MODES:
        if candidate == other:
            continue
        differences = []
        for block in range(4):
            for visit in range(5):
                left = visits[block, visit, candidate]
                right = visits[block, visit, other]
                action = right["actionMs"] - left["actionMs"]
                total = action + right["openMs"] - left["openMs"]
                differences.append((round(action, 3), round(total, 3)))
        actions, totals = zip(*differences)
        results[other] = dict(pairs=len(actions), actionWins=sum(d > 0 for d in actions),
                              totalWins=sum(d > 0 for d in totals),
                              actionSavedMs=q(actions), totalSavedMs=q(totals))
    return results


def summarize(data):
    verify(data)
    modes = {}
    for mode in MODES:
        rows = [r for r in data["rows"] if r["arm"] == mode]
        times = [r["actionMs"] for r in rows]
        total = [round(r["openMs"] + r["actionMs"], 3) for r in rows]
        modes[mode] = dict(saves=len(rows), actionMs=q(times), actionP95=q(times, .95),
                           openAndActionMs=q(total), totalP95=q(total, .95),
                           openMs=q(r["openMs"] for r in rows),
                           engineMs=q(sum(t["elapsedUs"] for t in r["trace"]) for r in rows) / 1000,
                           calls=len(rows[0]["trace"]), bytes=q(sum(t["bytes"] for t in r["trace"]) for r in rows),
                           requestBytes=q(sum(len(t["request"].encode()) + 1 for t in r["trace"]) for r in rows),
                           rssMiB=q(r["rssKiB"]["flesh"] for r in rows) / 1024,
                           footprintMiB=q(r["rssKiB"]["footprint"] for r in rows) / 1024,
                           deltas=sum((t.get("observation") or {}).get("kind") == "delta"
                                      for r in rows for t in r["trace"]))
    return modes
