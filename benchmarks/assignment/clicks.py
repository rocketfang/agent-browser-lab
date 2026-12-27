"""Matched two-click run and a separate deliberately moving-target test."""

import csv
import json
import random
import threading
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path

from compare import BASE, HOST, PORT, browser, sync_playwright
from private import isolated, prepare
from trial import BINS, SITES, STATE, Form, H, W, client, visit


@contextmanager
def setup(ws, driver, pw):
    if driver != "mouse":
        with client(ws, driver, pw) as routines:
            yield routines
        return
    b = pw.chromium.connect_over_cdp(ws, timeout=8000)
    try:
        p = b.contexts[0].pages[0]
        p.set_viewport_size({"width": W, "height": H})
        p.set_default_timeout(4200)
        yield (
            p.goto,
            p.evaluate,
            lambda sel, x, y: p.mouse.click(x, y),
            lambda: p.screenshot(type="png"),
        )
    finally:
        b.close()


def challenge(c, job, swap):
    nav, evaluate, click, _ = c
    nav(BASE + "/" + str(job))
    sel = '[data-site="River Bend"]'
    point = evaluate(STATE + "(" + json.dumps(sel) + ")")
    assert (
        point["hit"]
        and not point["audit"]
        and point["visit"] == str(job)
        and point["listed"] == SITES
    )
    if swap:
        evaluate(
            "(()=>{let a=document.querySelectorAll('.row');a[0].before(a[1]);return true})()"
        )
    click(sel, point["x"], point["y"])
    final = evaluate(STATE + "(" + json.dumps(sel) + ")")
    assert final["visit"] == str(job) and final["listed"] == (
        [SITES[1], SITES[0], SITES[2]] if swap else SITES
    )
    assert len(final["audit"]) == 1 and final["audit"][0][1]
    target = final["audit"][0][0]
    assert final["label"] == "Selected " + target
    return {
        "job": job,
        "target": "River Bend",
        "received": target,
        "swapped": int(swap),
        "correct": int(target == "River Bend"),
    }


def run():
    prepare()
    combos = [
        ("blood", "mouse"),
        ("chromium", "direct"),
        ("blood", "playwright"),
        ("chromium", "mouse"),
        ("blood", "direct"),
        ("chromium", "playwright"),
    ]
    rng = random.Random(14022)
    with (
        isolated(),
        ThreadingHTTPServer((HOST, PORT), Form) as server,
        sync_playwright() as pw,
        Path("raw/clicks.csv").open("x") as out,
        Path("raw/shift.csv").open("x") as shifts,
    ):
        threading.Thread(target=server.serve_forever, daemon=True).start()
        writing = None
        special = None
        for block in range(6):
            plan = SITES.copy() + [SITES[block % 3]]
            rng.shuffle(plan)
            for engine, driver in combos[block:] + combos[:block]:
                print("Block", block, engine, driver, flush=True)
                meta = {"engine": engine, "driver": driver, "block": block}
                with browser(engine, BINS[engine]) as ws, setup(ws, driver, pw) as c:
                    for i, site in enumerate(["North Ridge", "Oak Grove"] + plan):
                        row, _ = visit(c, 1000 * block + i + 1, site, "act")
                        if i < 2:
                            continue
                        row = {**meta, **row}
                        if writing is None:
                            writing = csv.DictWriter(out, fieldnames=row.keys())
                            writing.writeheader()
                        writing.writerow(row)
                    for j in range(2):
                        row = {
                            **meta,
                            **challenge(
                                c, 1000 * block + 100 + j, (block + j) % 2 == 1
                            ),
                        }
                        if special is None:
                            special = csv.DictWriter(shifts, fieldnames=row.keys())
                            special.writeheader()
                        special.writerow(row)
                    out.flush()
                    shifts.flush()
        server.shutdown()


if __name__ == "__main__":
    run()
