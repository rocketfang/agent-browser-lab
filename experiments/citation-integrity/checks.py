"""Synthetic pixel witnesses. Nothing here renders HTML or starts a browser."""
import base64
import binascii
import json
import struct
import sys
import zlib
from copy import deepcopy

from audit import audit


def chunk(tag, body):
    return (struct.pack(">I", len(body)) + tag + body +
            struct.pack(">I", binascii.crc32(tag+body)))


def encode_viewport(raw):
    header = struct.pack(">IIBBBBB", 960, 600, 8, 2, 0, 0, 0)
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
           + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))
    return base64.b64encode(png).decode("ascii")


def witness(key):
    # Deliberately sparse flat samples on gray. These cannot be mistaken for
    # a screenshot of the newspaper and are independent of the fixture's JS.
    ink, paper = "193740", "f6efdc"
    stride = 2881
    raw = bytearray((b"\x00"+b"\xd2"*2880)*600)

    def block(x, y, color):
        for row in range(y-4, y+5):
            offset = row*stride + (x-4)*3 + 1
            raw[offset:offset+27] = bytes.fromhex(color)*9

    block(24, 30, ink)
    if key in ("results", "lost"):
        block(106, 192, "167568" if key == "results" else "a74727")
        block(752, 192, ink)
        block(103, 294, "a74727")
        block(103, 430, "167568")
    else:
        stamps, highs = {
            "B12": ({2,3,4,5}, {0,1,4,5}),
            "B13": ({0,1,6,7}, {2,3,6,7}),
            "A13": ({0,2,5,7}, {0,2,4,6}),
            "mixed": ({0,1,6,7}, {0,1,4,5}),
        }[key]
        for i in range(8):
            block(672+i*24, 204, ink if i in stamps else paper)
            block(548+i*40, 350, ink if i in highs else paper)
            block(548+i*40, 407, ink)
    return encode_viewport(raw)


def sample():
    samples = {k: witness(k) for k in ("results", "B12", "B13")}
    steps = []
    for i, (key, pops) in enumerate(zip(
        ["results","B12","B13","B12","results","B12","B13"], [0,0,0,1,2,3,4]
    ), 1):
        page = key == "results"
        steps.append(dict(
            session="synthetic-one", sequence=i, pops=pops, ready=True, state=key,
            fragment="#results?topic=tides&page=2" if page else "#issue/B/"+key[1:],
            heading="Results page 2" if page else "Issue B / scan "+key[1:],
            topic="Tides" if page else None, png=samples[key],
        ))
    return {"kind": "synthetic", "steps": steps}


def verify(original):
    report = audit(original)
    assert (report["verdict"], report["passed"]) == ("pass", 7)
    print("control: 7/7")
    for name, index, change, reason in [
        ("old scan", 3, {"png":original["steps"][1]["png"]}, "painted B12, expected B13"),
        ("wrong issue", 3, {"png":witness("A13")}, "painted A13, expected B13"),
        ("stale body", 7, {"png":witness("mixed")}, "unrecognized or mixed scan"),
        ("stale filter", 5, {"topic":"All subjects"}, "topic"),
        ("filter painted incorrectly", 5, {"png":witness("lost")}, "filter pixels"),
        ("document reload", 6, {"session":"synthetic-two"}, "document changed"),
        ("wrong history", 4, {"pops":0}, "pops"),
        ("no capture", 2, {"png":None}, "unusable or missing viewport"),
        ("missing step", 4, None, "missing observation"),
        ("unavailable traversal", 6, {"unsupported":True}, "unsupported operation"),
    ]:
        bundle = deepcopy(original)
        if change is None:
            del bundle["steps"][index-1]
        else:
            bundle["steps"][index-1].update(change)
        result = audit(bundle)
        outcome = "inconclusive" if name in (
            "no capture", "missing step", "unavailable traversal"
        ) else "fail"
        assert result["verdict"] == outcome and result["passed"] == 6, name
        assert result["issues"] == {index:[reason]}, result
        print(name, index, outcome, reason)


def run_checks(generate, check):
    if sys.argv[1:] == ["--sample"]:
        print(json.dumps(generate(), separators=(",", ":")))
    elif sys.argv[1:]:
        sys.exit("Expected no arguments or --sample")
    elif not __debug__:
        sys.exit("Checks require Python assertions")
    else:
        check(generate())


if __name__ == "__main__":
    run_checks(sample, verify)
