"""Headless Servo's WebDriver route for the local assignment benchmark."""

import base64
import io
import json
import os
import random
import statistics
import subprocess
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image
from private import isolated, prepare

ROOT = Path(__file__).resolve().parent
SERVO = Path(os.getenv("SERVO_BIN", ROOT / "servo/servoshell")).resolve()
FILE = Path(os.getenv("FIXTURE", ROOT / "dispatch.html"))
PAGE = (
    FILE.read_text()
    .replace("<main>", '<main data-visit="VISIT">')
    .replace(
        "</script>",
        """window.audit=[];
    document.addEventListener('click',e=>audit.push([e.target.dataset.site||e.target.id,e.isTrusted]),true);
    </script>""",
    )
)
SITES = ["Oak Grove", "River Bend", "North Ridge"]
STATE = """
const target=document.querySelector(arguments[0]);
const box=target.getBoundingClientRect(), x=box.x+box.width/2, y=box.y+box.height/2;
return {visit:document.querySelector('main').dataset.visit,
        screen:[innerWidth,innerHeight],
        listed:Array.from(document.querySelectorAll('[data-site]'),el=>el.dataset.site),
        label:document.querySelector('output').textContent,
        audit:window.audit,hit:document.elementFromPoint(x,y)===target};
"""


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def do_GET(self):
        job = self.path.strip("/")
        if not job.isdigit():
            self.send_error(404)
            return
        data = PAGE.replace("VISIT", job).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def api(path, data=None, method=None):
    req = urllib.request.Request(
        "http://127.0.0.1:7832" + path,
        method=method,
        data=json.dumps(data).encode() if data is not None else None,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as f:
            return json.load(f)["value"]
    except urllib.error.HTTPError as e:
        raise RuntimeError(e.read().decode()) from e


def session(child):
    for _ in range(120):
        if child.poll() is not None:
            raise RuntimeError(f"Servo exited with {child.returncode}")
        try:
            if api("/status")["ready"]:
                break
        except urllib.error.URLError:
            pass
        time.sleep(0.05)
    else:
        raise TimeoutError("WebDriver did not start")
    return (
        "/session/"
        + api("/session", {"capabilities": {"alwaysMatch": {}}})["sessionId"]
    )


def visit(sid, job, site, task):
    expected = dict(
        visit=str(job),
        screen=[960, 600],
        listed=SITES,
        label="Choose a site",
        audit=[],
        hit=True,
    )

    def check(selector):
        state = api(sid + "/execute/sync", {"script": STATE, "args": [selector]})
        if state != expected:
            raise ValueError((state, expected))
        return state

    def click(selector):
        node = api(sid + "/element", {"using": "css selector", "value": selector})
        identity = node["element-6066-11e4-a52e-4f735466cecf"]
        api(sid + "/element/" + identity + "/click", {})

    selector = f'[data-site="{site}"]'
    start = time.perf_counter_ns()
    api(sid + "/url", {"url": f"http://127.0.0.1:8931/{job}"})
    observed = check(selector)
    if task != "read":
        click(selector)
        expected.update(label="Selected " + site, audit=[[site, True]])
        check("#confirm")
        click("#confirm")
        expected.update(
            label="Assigned to " + site, audit=[[site, True], ["confirm", True]]
        )
        observed = check("#confirm")
    img = base64.b64decode(api(sid + "/screenshot")) if task == "png" else None
    total = (time.perf_counter_ns() - start) / 1e6
    if img is not None:
        png = Image.open(io.BytesIO(img))
        png.load()
        if png.size != (960, 600) or png.convert("L").getextrema()[0] >= 190:
            raise ValueError("Invalid screenshot")
    return dict(job=job, site=site, task=task, ms=total, result=observed), img


def main():
    prepare()
    rng = random.Random(79212)
    rows = []
    with isolated(), ThreadingHTTPServer(("127.0.0.1", 8931), Handler) as server:
        os.environ.update(
            XDG_RUNTIME_DIR=os.environ["HOME"],
            LIBGL_ALWAYS_SOFTWARE="true",
            EGL_PLATFORM="surfaceless",
        )
        version = subprocess.check_output([SERVO, "--version"], text=True).strip()
        print(version, flush=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        for block in range(4):
            plan = [(s, t) for t in ["read", "act", "png"] for s in SITES * 2]
            rng.shuffle(plan)
            print("Block", block, flush=True)
            with subprocess.Popen(
                [
                    SERVO,
                    "--headless",
                    "--webdriver=7832",
                    "--window-size=960x600",
                    "--temporary-storage",
                    "about:blank",
                ]
            ) as child:
                try:
                    sid = session(child)
                    for i, (site, task) in enumerate(
                        [("River Bend", t) for t in ("read", "act", "png")] + plan
                    ):
                        row, img = visit(sid, 1000 * block + i + 1, site, task)
                        if i < 3:
                            continue
                        rows.append(row)
                        if img and site == "River Bend" and block == 0:
                            Path("raw/servo.png").write_bytes(img)
                    api(sid, method="DELETE")
                finally:
                    if child.poll() is None:
                        child.kill()
        server.shutdown()
    stats = {}
    for task in ["read", "act", "png"]:
        times = sorted(row["ms"] for row in rows if row["task"] == task)
        if len(times) != 24:
            raise ValueError("Unexpected number of samples")
        stats[task] = {
            "n": len(times),
            "median_ms": statistics.median(times),
            "p95_ms": times[22],
        }
    print(stats)
    Path("raw/servo.json").write_text(
        json.dumps(dict(version=version, summary=stats, rows=rows), indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
