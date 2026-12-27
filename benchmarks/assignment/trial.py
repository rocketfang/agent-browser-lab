"""Measure validated reads, two trusted clicks, and optional screenshot on a small local page."""

import base64
import csv
import io
import json
import os
import random
import sys
import threading
import time
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path

from compare import (
    BASE,
    HOST,
    PORT,
    Fixture,
    SimpleCDP,
    browser,
    connect,
    sync_playwright,
)
from PIL import Image
from private import isolated, prepare

DRIVERS = ["direct", "playwright"]
BINS = {
    "blood": os.environ.get("BLOOD_BIN", "blood-browser"),
    "chromium": os.environ.get("CHROMIUM_BIN", "/usr/bin/chromium"),
}
W, H = 960, 600
SOURCE = (
    Path("dispatch.html")
    .read_text()
    .replace(
        "</script>",
        """
window.audit=[];
document.addEventListener('click',e=>audit.push([e.target.dataset.site||e.target.id,e.isTrusted]),true);
</script>""",
    )
    .replace("<main>", '<main data-visit="VISIT">')
)


class Form(Fixture):
    def do_GET(self):
        visit = self.path.strip("/")
        if not visit.isdigit():
            self.send_error(404)
            return
        data = SOURCE.replace("VISIT", visit).encode()
        self.send_response(200)
        for k, v in {
            "Content-Type": "text/html; charset=utf-8",
            "Content-Length": str(len(data)),
            "Cache-Control": "no-store",
        }.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)


SITES = ["Oak Grove", "River Bend", "North Ridge"]
STATE = """(sel=>{const target=document.querySelector(sel),b=target.getBoundingClientRect(),x=b.x+b.width/2,y=b.y+b.height/2;
return {visit:document.querySelector('main').dataset.visit,listed:Array.from(document.querySelectorAll('[data-site]'),el=>el.dataset.site),
screen:[innerWidth,innerHeight],label:document.querySelector('output').textContent,audit:window.audit,x,y,hit:document.elementFromPoint(x,y)===target}})"""


@contextmanager
def client(ws, driver, pw):
    if driver == "direct":
        with connect(ws, proxy=None, compression=None, close_timeout=1) as conn:
            c = SimpleCDP(conn)
            c.attach()
            c.command(
                "Emulation.setDeviceMetricsOverride",
                width=W,
                height=H,
                deviceScaleFactor=1,
                mobile=False,
            )

            def evaluate(expr):
                res = c.command(
                    "Runtime.evaluate",
                    expression=expr,
                    returnByValue=True,
                    awaitPromise=True,
                )
                if "exceptionDetails" in res:
                    raise ValueError(res)
                return res["result"]["value"]

            def click(sel, x, y):
                c.command("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
                for kind in ["mousePressed", "mouseReleased"]:
                    c.command(
                        "Input.dispatchMouseEvent",
                        type=kind,
                        x=x,
                        y=y,
                        button="left",
                        clickCount=1,
                    )

            def capture():
                return base64.b64decode(
                    c.command("Page.captureScreenshot", format="png")["data"]
                )

            yield c.navigate, evaluate, click, capture
    else:
        b = pw.chromium.connect_over_cdp(ws, timeout=8000)
        try:
            p = b.contexts[0].pages[0]
            p.set_viewport_size({"width": W, "height": H})
            p.set_default_timeout(4200)
            yield (
                p.goto,
                p.evaluate,
                lambda sel, x, y: p.locator(sel).click(),
                lambda: p.screenshot(type="png"),
            )
        finally:
            b.close()


def visit(browser_client, job, site, steps):
    nav, evaluate, click, capture = browser_client
    start = time.perf_counter_ns()
    nav(BASE + "/" + str(job))
    sel = '[data-site="' + site + '"]'
    expected = {
        "visit": str(job),
        "screen": [W, H],
        "label": "Choose a site",
        "audit": [],
        "listed": SITES,
        "hit": True,
    }

    def check():
        state = evaluate(STATE + "(" + json.dumps(sel) + ")")
        xy = state.pop("x"), state.pop("y")
        if state != expected:
            raise ValueError((state, expected))
        return xy

    xy = check()
    t1 = time.perf_counter_ns()
    if steps in ("act", "png"):
        click(sel, *xy)
        expected.update(label="Selected " + site, audit=[[site, True]])
        sel = "#confirm"
        xy = check()
        click(sel, *xy)
        expected.update(
            label="Assigned to " + site, audit=[[site, True], ["confirm", True]]
        )
        check()
    t2 = time.perf_counter_ns()
    pic = capture() if steps == "png" else None
    end = time.perf_counter_ns()
    if pic is not None:
        img = Image.open(io.BytesIO(pic))
        img.load()
        if img.size != (W, H) or img.convert("L").getextrema()[0] >= 190:
            raise ValueError("invalid image")
    return {
        "task": steps,
        "job": job,
        "site": site,
        "total_ms": (end - start) / 1e6,
        "load_read_check_ms": (t1 - start) / 1e6,
        "action_ms": (t2 - t1) / 1e6,
        "image_ms": (end - t2) / 1e6 if pic else 0,
        "result": expected["label"],
        "clicks": len(expected["audit"]),
    }, pic


def main():
    prepare()
    smoke = "--smoke" in sys.argv
    dest = Path("raw/smoke.csv" if smoke else "raw/trials.csv")
    combos = [
        ("blood", "direct"),
        ("chromium", "playwright"),
        ("chromium", "direct"),
        ("blood", "playwright"),
    ]
    rng = random.Random(79212)
    with (
        isolated(),
        ThreadingHTTPServer((HOST, PORT), Form) as server,
        sync_playwright() as pw,
        dest.open("w" if smoke else "x") as out,
    ):
        threading.Thread(target=server.serve_forever, daemon=True).start()
        writer = None
        for block in range(1 if smoke else 4):
            tasks = [
                (s, t)
                for t in ["read", "act", "png"]
                for s in SITES * (1 if smoke else 2)
            ]
            rng.shuffle(tasks)
            for engine, driver in combos[block:] + combos[:block]:
                print("Running", block, engine, driver, flush=True)
                with browser(engine, BINS[engine]) as ws, client(ws, driver, pw) as c:
                    for i, (site, task) in enumerate(
                        [("River Bend", t) for t in ["read", "act", "png"]] + tasks
                    ):
                        row, pic = visit(c, 1000 * block + i + 1, site, task)
                        if i < 3:
                            continue
                        if pic and site == "River Bend" and block == 0 and not smoke:
                            Path(f"raw/{engine}-{driver}.png").write_bytes(pic)
                        row = {
                            "block": block,
                            "engine": engine,
                            "driver": driver,
                            **row,
                        }
                        if writer is None:
                            writer = csv.DictWriter(out, fieldnames=row.keys())
                            writer.writeheader()
                        writer.writerow(row)
                    out.flush()
        server.shutdown()


if __name__ == "__main__":
    main()
