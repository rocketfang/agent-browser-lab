"""Local-only prototype. Re-resolve a button by identity before each coordinate click.
The last test moves the button after that lookup, exposing the remaining race.
"""

import csv
import json
import random
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

from compare import BASE, HOST, PORT, browser
from private import isolated, prepare
from trial import BINS, SITES, STATE, Form, H, W, client

SHUFFLE = (
    "(()=>{const a=document.querySelectorAll('.row');a[0].before(a[1]);return true})()"
)


def verify_target(evaluate, selector, job, prior, label, listed):
    js = (
        "(()=>{const s="
        + json.dumps(selector)
        + ";return document.querySelectorAll(s).length===1?"
        + STATE
        + "(s):null})()"
    )
    info = evaluate(js)
    if info is None:
        raise RuntimeError("missing or ambiguous")
    point = info.pop("x"), info.pop("y")
    want = dict(
        visit=str(job), screen=[W, H], hit=True, listed=listed, label=label, audit=prior
    )
    if info != want:
        raise ValueError([info, want])
    return point


def swap(evaluate):
    if evaluate(SHUFFLE) is not True:
        raise RuntimeError("test rearrangement failed")


def case(c, job, phase, site):
    nav, evaluate, click, capture = c
    start = time.perf_counter_ns()
    nav(BASE + "/" + str(job))
    sel = '[data-site="' + site + '"]'
    original = verify_target(evaluate, sel, job, [], "Choose a site", SITES)
    if phase == "before":
        swap(evaluate)
    order = [SITES[1], SITES[0], SITES[2]]

    # The selected application's complete site set is known. Permit a change of order only.
    def resolve(selector, log, label):
        js = (
            "(()=>{const s="
            + json.dumps(selector)
            + ";return document.querySelectorAll(s).length===1?"
            + STATE
            + "(s):null})()"
        )
        data = evaluate(js)
        if data is None:
            raise RuntimeError("missing or ambiguous")
        point = data.pop("x"), data.pop("y")
        data["listed"] = sorted(data["listed"])
        if data != dict(
            visit=str(job),
            screen=[W, H],
            hit=True,
            listed=sorted(SITES),
            label=label,
            audit=log,
        ):
            raise ValueError(data)
        return point

    newposition = resolve(sel, [], "Choose a site")
    if phase == "after":
        swap(evaluate)
    click(sel, *newposition)
    point = evaluate(STATE + '("#confirm")')
    if (
        point["visit"] != str(job)
        or len(point["audit"]) != 1
        or point["audit"][0][1] is not True
    ):
        raise RuntimeError(point)
    actual = point["audit"][0][0]
    if (
        point["listed"] != (SITES if phase == "stable" else order)
        or point["label"] != "Selected " + actual
    ):
        raise RuntimeError(point)
    correct = actual == site
    if correct:
        audit = [[site, True]]
        pos = resolve("#confirm", audit, "Selected " + site)
        click("#confirm", *pos)
        verify_target(
            evaluate,
            "#confirm",
            job,
            audit + [["confirm", True]],
            "Assigned to " + site,
            point["listed"],
        )
    done = time.perf_counter_ns()
    return dict(
        job=job,
        phase=phase,
        intended=site,
        received=actual,
        changed=int(original != newposition),
        correct=int(correct),
        confirmed=int(correct),
        duration=(done - start) / 1e6,
    )


def run():
    prepare()
    rng = random.Random(37159)
    with (
        isolated(),
        ThreadingHTTPServer((HOST, PORT), Form) as server,
        Path("raw/recheck.csv").open("x") as out,
    ):
        threading.Thread(target=server.serve_forever, daemon=True).start()
        writer = None
        for block in range(4):
            plan = (
                [("stable", s) for s in SITES * 2]
                + [("before", s) for s in SITES[:2] * 3]
                + [("after", s) for s in SITES[:2] * 3]
            )
            rng.shuffle(plan)
            for engine in (
                ["blood", "chromium"] if block % 2 == 0 else ["chromium", "blood"]
            ):
                print(block, engine, flush=True)
                with (
                    browser(engine, BINS[engine]) as ws,
                    client(ws, "direct", None) as c,
                ):
                    for i, (phase, site) in enumerate(
                        [("stable", s) for s in SITES] + plan
                    ):
                        rec = case(c, 1000 * block + i + 1, phase, site)
                        if i < 3:
                            continue
                        row = dict(engine=engine, block=block, **rec)
                        if writer is None:
                            writer = csv.DictWriter(out, fieldnames=row.keys())
                            writer.writeheader()
                        writer.writerow(row)
                    out.flush()
        server.shutdown()


if __name__ == "__main__":
    run()
