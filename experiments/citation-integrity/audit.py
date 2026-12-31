"""Read only an observation bundle from stdin. No page, network or browser access."""
import base64
import binascii
import json
import struct
import sys
import zlib

W, H = 960, 600
ROUTE = ("results", "B12", "B13", "B12", "results", "B12", "B13")
# Independent catalogue of plate IDs and eight high/low tide readings.
PLATES = {"A12": (0x5A, 0x55), "A13": (0xA5, 0xAA),
          "B12": (0x3C, 0xCC), "B13": (0xC3, 0x33)}
INK, PAPER = (25, 55, 64), (246, 239, 220)
TEAL, RUST = (22, 117, 104), (167, 71, 39)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def decode(png):
    """Bounded non-interlaced, 8-bit RGB/RGBA PNG. Reject bad CRC or partial data."""
    require(isinstance(png, str) and 0 < len(png) <= 4_000_000, "missing or large viewport")
    data = base64.b64decode(png, validate=True)
    require(data.startswith(b"\x89PNG\r\n\x1a\n"), "not PNG")
    pos, n, buf = 8, 0, bytearray()
    while True:
        require(pos + 12 <= len(data), "truncated PNG")
        size, tag = struct.unpack_from(">I4s", data, pos)
        stop = pos + 8 + size
        require(stop + 4 <= len(data), "incomplete chunk")
        payload = data[pos+8:stop]
        require(binascii.crc32(tag + payload) == int.from_bytes(data[stop:stop+4], "big"),
                "bad checksum")
        if not n:
            require(tag == b"IHDR" and size == 13, "missing PNG header")
            w, h, bits, mode, comp, filt, interlace = struct.unpack(">IIBBBBB", payload)
            require((w, h, bits, comp, filt, interlace) == (W, H, 8, 0, 0, 0)
                    and mode in (2, 6), "need 960x600 RGB or RGBA, 8-bit noninterlaced")
            n = 3 if mode == 2 else 4
        elif tag == b"IDAT":
            buf.extend(payload)
        elif tag == b"IEND":
            require(not size and stop + 4 == len(data), "invalid PNG end")
            break
        elif tag == b"tRNS" or (tag[0] < 97 and tag != b"PLTE"):
            raise ValueError("unsupported PNG chunk")
        pos = stop + 4
    stride = W*n + 1
    inflater = zlib.decompressobj()
    raw = inflater.decompress(buf, H*stride + 1)
    require(len(raw) == H*stride and inflater.eof and not inflater.unused_data,
            "invalid image stream")
    pixels = bytearray(raw)
    for start in range(0, len(raw), stride):
        kind = raw[start]
        if kind == 0:
            continue
        require(kind <= 4, "bad PNG filter")
        for i in range(start+1, start+stride):
            a = pixels[i-n] if i > start+n else 0
            b = pixels[i-stride] if start else 0
            if kind == 1:
                delta = a
            elif kind == 2:
                delta = b
            elif kind == 3:
                delta = (a+b)//2
            else:
                c = pixels[i-stride-n] if start and i > start+n else 0
                p = a+b-c
                delta = min((a, b, c), key=lambda v: abs(p-v))
            pixels[i] = (raw[i]+delta) & 255

    def patch(x, y, rgb):
        for dy in (-2, 0, 2):
            for dx in (-2, 0, 2):
                off = (y+dy)*stride + 1 + (x+dx)*n
                if n == 4 and pixels[off+3] != 255:
                    return False
                if any(abs(pixels[off+j]-v) > 10 for j, v in enumerate(rgb)):
                    return False
        return True
    return patch


def identify(patch, key):
    if not patch(24, 30, INK):
        return "viewport alignment"
    if key == "results":
        if not patch(106, 192, TEAL):
            return "filter pixels"
        if not (patch(752, 192, INK) and patch(103, 294, RUST) and patch(103, 430, TEAL)):
            return "results layout"
        return None

    def strip(x, y, pitch):
        bits = 0
        for i in range(8):
            at = x + i*pitch
            dark = patch(at, y, INK)
            if not dark and not patch(at, y, PAPER):
                return None
            bits = 2*bits + int(dark)
        return bits

    plate, chart = strip(672, 204, 24), strip(548, 350, 40)
    if not all(patch(548+i*40, 407, INK) for i in range(8)):
        return "scan not visible"
    if (plate, chart) == PLATES[key]:
        return None
    for other, values in PLATES.items():
        if (plate, chart) == values:
            return "painted " + other + ", expected " + key
    return "unrecognized or mixed scan"


def audit(bundle):
    require(isinstance(bundle, dict) and bundle.get("kind") in ("synthetic", "capture"),
            "unknown bundle")
    steps = bundle.get("steps")
    require(isinstance(steps, list) and len(steps) <= 7, "invalid checkpoint count")
    seen, session, issues = {}, None, {}
    for row in steps:
        require(isinstance(row, dict), "malformed observation")
        i = row.get("sequence")
        require(type(i) is int and max(seen, default=0) < i <= len(ROUTE),
                "invalid, repeated or reordered checkpoint")
        seen[i] = row
    for i, key in enumerate(ROUTE, 1):
        row = seen.get(i)
        if not row:
            issues[i] = ["missing observation"]
            continue
        if row.get("unsupported") is True:
            issues[i] = ["unsupported operation"]
            continue
        results = key == "results"
        expected = dict(
            fragment="#results?topic=tides&page=2" if results else "#issue/B/" + key[1:],
            heading="Results page 2" if results else "Issue B / scan " + key[1:],
            topic="Tides" if results else None, state=key, pops=max(0, i-3), ready=True,
        )
        wrong = [k for k, v in expected.items() if k not in row or type(row[k]) is not type(v)
                 or row[k] != v]
        if session is None:
            session = row.get("session")
        if not isinstance(session, str) or not session or row.get("session") != session:
            wrong.append("document changed")
        try:
            problem = identify(decode(row.get("png")), key)
            if problem:
                wrong.append(problem)
        except (TypeError, ValueError, zlib.error, struct.error):
            wrong.append("unusable or missing viewport")
        if wrong:
            issues[i] = wrong
    undecided = {"missing observation", "unsupported operation", "unusable or missing viewport"}
    failed = sum(any(s not in undecided for s in reasons) for reasons in issues.values())
    return dict(kind=bundle["kind"], passed=7-len(issues), failed=failed,
                inconclusive=len(issues)-failed, issues=issues,
                verdict="fail" if failed else "inconclusive" if issues else "pass",
                provenance="Caller supplied. Engine execution is not authenticated.")


def unique_fields(pairs):
    # An overwritten observation can otherwise turn a failed check into a pass.
    fields = dict(pairs)
    require(len(fields) == len(pairs), "duplicate observation field")
    return fields


def score_input(scorer, limit):
    try:
        raw = sys.stdin.buffer.read(limit + 1)
        require(len(raw) <= limit, "bundle too large")
        report = scorer(json.loads(raw, object_pairs_hook=unique_fields))
    except (ValueError, RecursionError):
        print('{"verdict":"invalid","reason":"malformed or inconsistent bundle"}')
        sys.exit(2)
    print(json.dumps(report, indent=2))
    sys.exit(0 if report["verdict"] == "pass" else 1)


if __name__ == "__main__":
    score_input(audit, 30_000_000)
