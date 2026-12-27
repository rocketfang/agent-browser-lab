"""Compare clients on a local, deterministic static page. Run in a loopback-only namespace."""

import argparse
import http.client
import itertools
import json
import os
import platform
import random
import signal
import socket
import statistics
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

from playwright.sync_api import sync_playwright
from websockets.sync.client import connect

HOST = "127.0.0.1"
PORT = 19278
CDP = 19279
BASE = f"http://{HOST}:{PORT}"
OPENER = build_opener(ProxyHandler({}))
SEED = 192781
EXTRACT = """({
  title: document.title,
  sample: document.querySelector('main').getAttribute('data-sample'),
  items: Array.from(document.querySelectorAll('li'), li => [li.getAttribute('data-key'), li.textContent])
})"""
ITEMS = [[str(i), f"Product {i:02}"] for i in range(1, 25)]
LIST = "".join(f'<li data-key="{key}">{value}</li>' for key, value in ITEMS)


class Fixture(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def do_GET(self):
        parts = self.path.split("/")
        if len(parts) != 3 or parts[1] != "catalog" or not parts[2].isdigit():
            self.send_error(404)
            return
        sample = parts[2]
        body = (
            f"<!doctype html><title>Catalog {sample}</title>"
            f'<main data-sample="{sample}"><ul>{LIST}</ul></main>'
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class CatalogParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.data = {"title": "", "sample": None, "items": []}
        self.field = None

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "main":
            self.data["sample"] = values.get("data-sample")
        elif tag == "li":
            self.data["items"].append([values.get("data-key"), ""])
        self.field = tag

    def handle_endtag(self, tag):
        self.field = None

    def handle_data(self, text):
        if self.field == "title":
            self.data["title"] += text
        elif self.field == "li":
            self.data["items"][-1][1] += text


class SimpleCDP:
    def __init__(self, ws):
        self.ws = ws
        self.session = None
        self.counter = itertools.count(1)
        self.events = []

    def receive(self):
        return json.loads(self.ws.recv(timeout=6))

    def command(self, method, **params):
        ident = next(self.counter)
        msg = {"id": ident, "method": method, "params": params}
        if self.session:
            msg["sessionId"] = self.session
        self.ws.send(json.dumps(msg))
        while True:
            reply = self.receive()
            if reply.get("id") == ident:
                if "error" in reply:
                    raise ValueError(reply["error"])
                return reply.get("result", {})
            if reply.get("sessionId") == self.session:
                self.events.append(reply)

    def attach(self):
        pages = self.command("Target.getTargets")["targetInfos"]
        target = next(t["targetId"] for t in pages if t["type"] == "page")
        self.session = self.command(
            "Target.attachToTarget", targetId=target, flatten=True
        )["sessionId"]
        self.command("Page.enable")

    def navigate(self, url):
        self.events.clear()
        response = self.command("Page.navigate", url=url)
        if response.get("errorText"):
            raise RuntimeError(response["errorText"])
        navigated = False
        while True:
            event = self.events.pop(0) if self.events else self.receive()
            if event.get("sessionId") != self.session:
                continue
            method = event.get("method")
            if method == "Page.frameNavigated":
                frame = event["params"]["frame"]
                if frame.get("id") == response["frameId"] and frame.get("url") == url:
                    navigated = True
            if navigated and method == "Page.loadEventFired":
                return

    def extract(self):
        reply = self.command(
            "Runtime.evaluate",
            expression=EXTRACT,
            returnByValue=True,
            awaitPromise=True,
        )
        if reply.get("exceptionDetails"):
            raise RuntimeError(reply["exceptionDetails"])
        return reply["result"]["value"]


@contextmanager
def browser(engine, binary):
    with tempfile.TemporaryDirectory(prefix="driver-profile-") as profile:
        flags = [f"--remote-debugging-port={CDP}", "about:blank"]
        if engine == "chromium":
            flags = [
                "--headless=new",
                "--disable-gpu",
                "--no-first-run",
                "--disable-extensions",
                "--disable-background-networking",
                "--disable-component-update",
                f"--user-data-dir={profile}",
            ] + flags
        with tempfile.TemporaryFile() as log:
            proc = subprocess.Popen(
                [binary, *flags], stdout=log, stderr=log, start_new_session=True
            )
            try:
                deadline = time.monotonic() + 8
                while time.monotonic() < deadline and proc.poll() is None:
                    try:
                        with OPENER.open(
                            f"http://{HOST}:{CDP}/json/version", timeout=0.25
                        ) as f:
                            ws = json.load(f)["webSocketDebuggerUrl"]
                        break
                    except OSError:
                        time.sleep(0.03)
                else:
                    log.seek(0)
                    raise RuntimeError(log.read()[-1500:].decode(errors="replace"))
                yield ws
            finally:
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                    proc.wait(timeout=3)
                except (ProcessLookupError, subprocess.TimeoutExpired):
                    pass
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait()


@contextmanager
def driver(engine, name, ws, pw):
    if name == "raw-cdp":
        with connect(ws, proxy=None, compression=None, close_timeout=1) as conn:
            raw = SimpleCDP(conn)
            raw.attach()
            yield raw.navigate, raw.extract
    else:
        ctx = pw.chromium.connect_over_cdp(ws)
        try:
            page = ctx.contexts[0].pages[0]

            def navigate(url):
                page.goto(url, wait_until="load", timeout=6000)

            yield navigate, lambda: page.evaluate(EXTRACT)
        finally:
            ctx.close()


def require_data(result, sample):
    expected = {"title": f"Catalog {sample}", "sample": str(sample), "items": ITEMS}
    if result != expected:
        raise ValueError(f"Extraction mismatch for fixture {sample}")


def browser_samples(args, row, pw, ids):
    engine, client = row["engine"], row["client"]
    with (
        browser(engine, getattr(args, engine)) as ws,
        driver(engine, client, ws, pw) as (navigate, extract),
    ):
        for warm, sample in ids:
            url = f"{BASE}/catalog/{sample}"
            start = time.perf_counter_ns()
            navigate(url)
            result = extract()
            done = time.perf_counter_ns()
            require_data(result, sample)
            before = time.perf_counter_ns()
            result = extract()
            after = time.perf_counter_ns()
            require_data(result, sample)
            if not warm:
                row["samples"].append(
                    {
                        "id": sample,
                        "navigate_extract_ms": (done - start) / 1e6,
                        "evaluate_only_ms": (after - before) / 1e6,
                    }
                )


def http_samples(row, ids):
    conn = http.client.HTTPConnection(HOST, PORT, timeout=6)
    try:
        for warm, sample in ids:
            before = time.perf_counter_ns()
            conn.request("GET", f"/catalog/{sample}")
            reply = conn.getresponse()
            if reply.status != 200:
                raise RuntimeError(reply.status)
            parser = CatalogParser()
            parser.feed(reply.read().decode())
            parser.close()
            after = time.perf_counter_ns()
            require_data(parser.data, sample)
            if not warm:
                row["samples"].append(
                    {"id": sample, "navigate_extract_ms": (after - before) / 1e6}
                )
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blood", required=True, type=Path)
    parser.add_argument("--chromium", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    assert {name for _, name in socket.if_nameindex()} == {"lo"}, (
        "Use isolated loopback namespace"
    )
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    with args.out.open("x") as f:
        f.write("{}\n")
    cells = [(e, c) for e in ("chromium", "blood") for c in ("raw-cdp", "playwright")]
    cells.append(("stdlib", "http-parser"))
    rng = random.Random(SEED)
    rows = []
    data = {
        "utc": datetime.now(timezone.utc).isoformat(),
        "seed": SEED,
        "python": platform.python_version(),
        "versions": {
            k: subprocess.check_output(
                [getattr(args, k), "--version"], text=True
            ).strip()
            for k in ("blood", "chromium")
        },
        "playwright": version("playwright"),
        "websockets": version("websockets"),
        "rows": rows,
    }
    with ThreadingHTTPServer((HOST, PORT), Fixture) as server, sync_playwright() as pw:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            for block in range(5):
                order = cells.copy()
                rng.shuffle(order)
                ids = [(j < 2, block * 100 + j) for j in range(8)]
                for engine, client in order:
                    row = {
                        "block": block,
                        "engine": engine,
                        "client": client,
                        "samples": [],
                    }
                    rows.append(row)
                    try:
                        if engine == "stdlib":
                            http_samples(row, ids)
                        else:
                            browser_samples(args, row, pw, ids)
                        row["ok"] = True
                    except Exception as exc:
                        row["ok"] = False
                        row["error"] = f"{type(exc).__name__}: {exc}"
                    args.out.write_text(json.dumps(data, indent=2) + "\n")
                    print(
                        block,
                        engine,
                        client,
                        row["ok"],
                        len(row["samples"]),
                        row.get("error", ""),
                        flush=True,
                    )
                    if not row["ok"]:
                        raise RuntimeError("Trial failed")
        finally:
            server.shutdown()
    for engine, client in cells:
        chosen = [
            s
            for row in rows
            if row["engine"] == engine and row["client"] == client
            for s in row["samples"]
        ]
        print(
            engine,
            client,
            len(chosen),
            statistics.median(s["navigate_extract_ms"] for s in chosen),
        )


if __name__ == "__main__":
    main()
