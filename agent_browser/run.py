"""Run a local page through a list of browser actions with explicit success conditions."""

import json
import subprocess
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image, ImageChops

from .engines import SIZE, MouseDispatchError, launch


def validate(plan):
    url = urlsplit(plan["url"])
    if (
        url.scheme != "http"
        or url.hostname not in ("127.0.0.1", "localhost", "::1")
        or url.username
    ):
        raise ValueError("Use a trusted local HTTP test application")
    steps = plan["steps"]
    if not isinstance(steps, list) or not steps:
        raise ValueError("At least one step is required")
    last_check = -1
    last_click = -1
    for i, row in enumerate(steps):
        if set(row) == {"expect", "text"}:
            selector = row["expect"]
            if not isinstance(row["text"], str):
                raise ValueError("Expected text must be a string")
            last_check = i
        elif set(row) == {"click"}:
            selector = row["click"]
            last_click = i
        elif row == {"screenshot": True}:
            continue
        else:
            raise ValueError(f"Invalid step {i + 1}")
        if not isinstance(selector, str) or not selector.strip():
            raise ValueError("A CSS selector is required")
    if last_check <= last_click:
        raise ValueError("Verify the result after the final click")
    if set(plan) != {"url", "steps"}:
        raise ValueError("Unknown plan keys")


@contextmanager
def example(*, posts=None):
    """Serve an actual in-memory save and read-back endpoint, scoped to this run."""
    page = Path(__file__).with_name("example.html").read_bytes()
    ledger = {}

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        disable_nagle_algorithm = True

        def reply(self, data, kind="text/plain"):
            self.send_response(200)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/":
                self.reply(page, "text/html")
            elif self.path == "/state":
                self.reply(ledger.get("record", b"Empty"))
            else:
                self.send_error(404)

        def do_POST(self):
            if posts is not None:
                posts.append("received")
            if self.path != "/state" or self.headers.get("Content-Length") != "10":
                self.send_error(400)
                return
            name = self.rfile.read(10)
            if name != b"River Bend" or "record" in ledger:
                self.send_error(409)
                return
            ledger["record"] = name
            if posts is not None:
                posts.append("saved")
            self.reply(b"OK")

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        try:
            yield (
                {
                    "url": f"http://127.0.0.1:{server.server_port}/",
                    "steps": [
                        {"expect": "#state", "text": "Empty"},
                        {"click": "#choose"},
                        {"expect": "#state", "text": "Selected River Bend"},
                        {"click": "#save"},
                        {"expect": "#state", "text": "Saved River Bend"},
                        {"screenshot": True},
                    ],
                },
                ledger,
            )
        finally:
            server.shutdown()


INSPECT = """(selector=>{
 const items=document.querySelectorAll(selector);
 if(items.length!==1)return {count:items.length};
 const el=items[0],rect=el.getBoundingClientRect();
 const x=rect.x+rect.width/2,y=rect.y+rect.height/2;
 const hit=document.elementFromPoint(x,y);
 const s=getComputedStyle(el);
 const visible=rect.width>0&&rect.height>0&&s.visibility==='visible'&&s.opacity!=='0';
 return {count:1,visible,text:el.textContent,point:[x,y],
         ready:visible&&!el.matches(':disabled')&&el.contains(hit)&&!el.closest('[inert],[aria-disabled=true]')};
})"""


def locate(browser, selector, text=None, timeout=3):
    end = time.monotonic() + timeout
    while True:
        data = browser.evaluate(INSPECT + "(" + json.dumps(selector) + ")")
        if data["count"] > 1:
            raise ValueError(f"Ambiguous selector {selector}")
        if data["count"] == 1:
            if text is None and data["ready"]:
                return data["point"]
            if text is not None and data["visible"] and data["text"] == text:
                return data["text"]
        if time.monotonic() >= end:
            wanted = "clickable center" if text is None else repr(text)
            raise TimeoutError(f"Expected {selector} {wanted}, observed {data}")
        time.sleep(0.015)


def visual(a, b, max_delta, allowance):
    with Image.open(BytesIO(a)) as x, Image.open(BytesIO(b)) as y:
        if x.size != SIZE or y.size != SIZE:
            raise ValueError("Screenshot dimensions changed")
        diffs = ImageChops.difference(x.convert("RGB"), y.convert("RGB"))
        r, g, blue = diffs.split()
        hist = ImageChops.lighter(ImageChops.lighter(r, g), blue).histogram()
        changed = sum(hist[max_delta + 1 :])
        fraction = changed / (SIZE[0] * SIZE[1])
        return {"pixels": changed, "fraction": fraction, "pass": fraction <= allowance}


def execute(browser, plan, out, engine, ledger=None, *, timeline=None):
    validate(plan)
    images = {}
    steps = []
    start = time.perf_counter()
    if timeline is not None:
        timeline["navigation"] = start
    browser.goto(plan["url"])
    if browser.evaluate("[innerWidth,innerHeight]") != list(SIZE):
        raise RuntimeError("Viewport mismatch")
    for i, step in enumerate(plan["steps"], 1):
        if timeline is not None:
            timeline[f"step:{i}"] = time.perf_counter()
        if "expect" in step:
            value = locate(browser, step["expect"], step["text"])
            steps.append({"step": i, "text": value})
        elif "click" in step:
            selector = step["click"]
            point = locate(browser, selector)
            if timeline is not None:
                timeline[f"dispatch:{i}"] = time.perf_counter()
            browser.click(selector, point)
            steps.append({"step": i, "click": selector})
        else:
            images[str(i)] = browser.screenshot()
    if timeline is not None:
        timeline["ledger"] = time.perf_counter()
    if ledger is not None and ledger != {"record": b"River Bend"}:
        raise RuntimeError("Server record does not match")
    end = time.perf_counter()
    if timeline is not None:
        timeline["done"] = end
    elapsed = (end - start) * 1000
    for step, img in images.items():
        with Image.open(BytesIO(img)) as decoded:
            decoded.load()
            if decoded.size != SIZE:
                raise ValueError("Invalid capture dimensions")
        (out / f"{engine}-{step}.png").write_bytes(img)
    return {"steps": steps, "task_ms": round(elapsed, 3)}, images


def compare(engines, plan, out, delta, ratio, replay=False, matcher="rgb"):
    if plan is not None:
        validate(plan)
        if len(engines) > 1 and not replay and any("click" in s for s in plan["steps"]):
            raise ValueError(
                "Use a disposable test application and --allow-replay for repeated clicks"
            )
    if matcher == "playwright" and (delta != 0 or ratio != 0):
        raise ValueError("The Playwright matcher uses its default thresholds")
    from contextlib import nullcontext

    out.mkdir(exist_ok=False, parents=True)
    results = {}
    reference = None
    skip_reason = None
    for engine in engines:
        if skip_reason:
            results[engine] = {"pass": False, "error": skip_reason}
            print(engine, "SKIPPED", "-", skip_reason)
            continue
        result = {"pass": False}
        interrupted = None
        try:
            with example() if plan is None else nullcontext((plan, None)) as (spec, db):
                with launch(engine) as browser:
                    try:
                        row, images = execute(browser, spec, out, engine, db)
                    except MouseDispatchError as error:
                        # Preserve the dispatch boundary even if teardown also fails.
                        if error.outcome == "indeterminate":
                            interrupted = error
                        raise
                    result.update(row)
            if engine == engines[0]:
                reference = images
                result["pass"] = True

            else:
                checks = {
                    k: visual(reference[k], v, delta, ratio) for k, v in images.items()
                }
                if matcher == "playwright" and images:
                    pairs = [
                        {
                            "id": k,
                            "a": str(out / f"{engines[0]}-{k}.png"),
                            "b": str(out / f"{engine}-{k}.png"),
                        }
                        for k in images
                    ]
                    checks = json.loads(
                        subprocess.check_output(
                            ["node", str(Path(__file__).with_name("match.cjs"))],
                            input=json.dumps(pairs).encode(),
                            timeout=30,
                        )
                    )
                    if set(checks) != set(images):
                        raise RuntimeError("Missing comparison")
                result.update(visual=checks)
                result["pass"] = set(images) == set(reference) and all(
                    v["pass"] for v in checks.values()
                )
        except Exception as e:
            result["error"] = f"{type(e).__name__} {e}"
            if interrupted is not None:
                if e is not interrupted:
                    result["error"] = (
                        f"MouseDispatchError {interrupted}. Cleanup failed. {result['error']}"
                    )
                # Only the built-in demo gets a separate ledger per engine.
                if plan is not None:
                    skip_reason = f"Skipped after an indeterminate click in {engine}"
            if engine == engines[0] and not skip_reason:
                skip_reason = "Skipped after a failed reference"
        results[engine] = result
        status = "PASS" if result["pass"] else "FAIL"
        if interrupted is not None:
            status = "INDETERMINATE"
        print(
            engine,
            status,
            result.get("task_ms", "-"),
            result.get("error", result.get("visual", "")),
        )
    record = {
        "reference": engines[0],
        "matcher": matcher,
        "max_channel_delta": delta,
        "allowed_fraction": ratio,
        "results": results,
    }
    (out / "results.json").write_text(json.dumps(record, indent=2) + "\n")
    return all(row["pass"] for row in results.values())
