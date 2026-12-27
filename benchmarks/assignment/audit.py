import csv
import json
from pathlib import Path
from statistics import median as med


def records(name):
    return list(csv.DictReader(Path("raw", name + ".csv").open()))


engines = ["blood", "chromium"]
clicks = records("clicks")
shift = records("shift")
assert len(clicks) == 144 and len(shift) == 72
assert len({(r["job"], r["site"]) for r in clicks}) == 24
assert all(
    r["result"] == "Assigned to " + r["site"] and int(r["clicks"]) == 2 for r in clicks
)


def measures(rows, field):
    assert len(rows) == 24
    data = sorted(float(r[field]) for r in rows)
    return {"n": len(data), "ms": med(data), "p95": data[22]}


methods = {}
for d in ["direct", "mouse", "playwright"]:
    m = methods[d] = {}
    for e in engines:

        def select(table, e=e, d=d):
            return [r for r in table if r["engine"] == e and r["driver"] == d]

        m[e] = measures(select(clicks), "total_ms")
        for x in ["0", "1"]:
            rows = [r for r in select(shift) if r["swapped"] == x]
            assert len(rows) == 6
            assert all(
                int(r["correct"]) == int(r["target"] == r["received"]) for r in rows
            )
            m[e]["stable" if x == "0" else "swapped"] = sum(
                int(r["correct"]) for r in rows
            )
    m["ratio"] = m["chromium"]["ms"] / m["blood"]["ms"]
proto = []
for f in ["recheck_first", "recheck"]:
    q = records(f)
    assert len(q) == 144
    rep = {}
    for phase in ["stable", "before", "after"]:
        m = rep[phase] = {}
        for e in engines:
            u = [r for r in q if r["engine"] == e and r["phase"] == phase]
            assert len(u) == 24 and len({r["job"] for r in u}) == 24
            assert all(
                int(r["confirmed"])
                == int(r["correct"])
                == int(r["intended"] == r["received"])
                for r in u
            )
            m[e] = dict(
                ok=sum(int(r["correct"]) for r in u),
                confirmed=sum(int(r["confirmed"]) for r in u),
                n=len(u),
            )
            if m[e]["ok"] == 24:
                m[e].update(measures(u, "duration"))
        if all(m[e]["ok"] == 24 for e in engines):
            m["ratio"] = m["chromium"]["ms"] / m["blood"]["ms"]
    proto.append(rep)
for d, m in methods.items():
    print(d, m)
for p in proto:
    for phase, val in p.items():
        print(phase, val)
Path("raw/comparison.json").write_text(
    json.dumps(dict(clicks=methods, checks=proto), indent=2) + "\n"
)
