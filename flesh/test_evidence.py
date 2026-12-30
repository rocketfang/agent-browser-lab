"""Challenge the native verifier using altered copies of a successful run."""
import argparse
import copy
import gzip
import json
from pathlib import Path

from fixture import strict_json
from verify import verify


def rewrite(reply, change):
    """Model a faulty server whose recorded fields agree with its wire reply."""
    rpc = strict_json(reply["wire"])
    content, = rpc["result"]["content"]
    parsed = strict_json(content["text"])
    change(parsed)
    reply.update(parsed)
    content["text"] = json.dumps(parsed)
    reply["wire"] = json.dumps(rpc)
    reply["bytes"] = len(reply["wire"].encode()) + 1


def duplicate_key(reply):
    reply["wire"] = '{"id":"000001",' + reply["wire"][1:]
    reply["bytes"] = len(reply["wire"].encode()) + 1


def wrong_request_id(reply):
    previous = strict_json(reply["wire"])["id"]
    for key in ("request", "wire"):
        reply[key] = reply[key].replace(previous, "000005", 1)


def challenge(data):
    verify(data)
    count = 0

    def reject(name, change, why):
        nonlocal count
        altered = copy.deepcopy(data)
        change(altered)
        try:
            verify(altered)
        except ValueError as exc:
            if why not in str(exc):
                raise AssertionError(f"{name} failed for the wrong reason: {exc}") from exc
            count += 1
            return
        raise AssertionError(f"Accepted invalid evidence: {name}")

    def delta(d):
        return next(r for r in d["rows"] if r["arm"] == "batch-delta")

    def probe(d, fault):
        return next(r for r in d["probes"] if r["arm"] == "batch-delta" and r["fault"] == fault)

    def reuse_reference(d):
        warmup = d["launches"][0]["warmup"]
        other = d["rows"][0]["initial"]["page"]["elements"][0]["ref"]
        for key in ("initial", "audit"):
            warmup[key]["page"]["elements"][0]["ref"] = other

    reject("wrong record", lambda d: delta(d).update(writes=["Other site"]), "Wrong ledger")
    reject("duplicate", lambda d: delta(d)["writes"].append("River Bend"), "Wrong ledger")
    reject("repeated submission", lambda d: delta(d)["submitted"].append("River Bend"), "repeated submission")
    reject("stale ref", lambda d: probe(d, "stale").update(pinned="not-current"), "original reference")
    reject("hidden post-save write", lambda d: probe(d, "partial").update(writes=[]), "Wrong ledger")
    reject("unsafe retry", lambda d: rewrite(probe(d, "partial")["trace"][0], lambda r: r.update(retrySafe=True)),
           "Unsafe partial receipt")
    reject("completion prefix", lambda d: rewrite(probe(d, "partial")["trace"][0], lambda r: r.update(completed=0)),
           "Wrong completion prefix")
    reject("missing delta", lambda d: rewrite(delta(d)["trace"][0], lambda r: r["observation"].update(base=42)),
           "Delta baseline lost")
    reject("boolean revision", lambda d: rewrite(delta(d)["trace"][0], lambda r: r["observation"].update(base=True)),
           "Delta baseline lost")
    reject("mixed delta", lambda d: rewrite(delta(d)["trace"][0], lambda r: r["observation"].update(page={})),
           "Unknown delta field")
    reject("wrong control", lambda d: delta(d)["initial"]["page"]["elements"][-1].update(name="Wrong"),
           "Changed control")
    reject("boolean state", lambda d: delta(d)["initial"]["page"]["elements"][2].update(disabled=1),
           "Invalid public element")
    reject("reset identity", reuse_reference, "Recycled reference")
    reject("move sequence", lambda d: probe(d, "stale")["moveAudit"].update(revision=4), "Unexpected move revision")
    reject("impossible clock", lambda d: rewrite(delta(d)["trace"][0], lambda r: r.update(elapsedUs=10**12)),
           "Engine time exceeds round trip")
    reject("contradictory result", lambda d: rewrite(delta(d)["trace"][0], lambda r: r.update(error="timeout")),
           "Contradictory success")
    reject("call count", lambda d: delta(d)["trace"].pop(), "Wrong call count")
    reject("replayed id", lambda d: wrong_request_id(delta(d)["trace"][0]), "intervening request")
    reject("duplicate field", lambda d: duplicate_key(delta(d)["trace"][0]), "Duplicate JSON key")
    reject("altered receipt", lambda d: delta(d)["trace"][0].update(completed=0), "Receipt differs")
    reject("altered request", lambda d: delta(d)["trace"][0].update(request="{}"), "Request differs")
    reject("wrong byte count", lambda d: delta(d)["trace"][0].update(bytes=1), "Incorrect MCP byte count")
    reject("probe coverage", lambda d: d["probes"].pop(), "Wrong sample count")
    reject("ledger reuse", lambda d: delta(d).update(caseId=d["probes"][0]["caseId"]), "repeated fixture ledger")
    reject("child process", lambda d: delta(d)["rssKiB"].update(children=1), "Unexpected runtime process")
    reject("RSS", lambda d: delta(d)["rssKiB"].update(flesh=0), "Unexpected runtime process")
    reject("clock", lambda d: delta(d).update(actionMs=-0.1), "Invalid timing")
    for invalid in ('{"result":{"ok":false,"ok":true}}', "[NaN]", "[Infinity]", "1e999"):
        try:
            strict_json(invalid)
        except ValueError:
            count += 1
            continue
        raise AssertionError("Ambiguous or nonfinite JSON accepted")
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    with gzip.open(args.evidence, "rt", encoding="utf-8") as stream:
        evidence = strict_json(stream.read())
    print("Rejected", challenge(evidence), "corruptions. No live actions.")
