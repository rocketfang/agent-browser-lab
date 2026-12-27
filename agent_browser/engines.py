"""Use a fresh browser profile per suite. No Playwright dependency for direct runs."""

import base64
import itertools
import json
import os
import signal
import socket
import subprocess
import tempfile
import time
from contextlib import contextmanager, suppress
from urllib.request import ProxyHandler, Request, build_opener

LOCAL = build_opener(ProxyHandler({}))
SIZE = (960, 600)


def local_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class CDP:
    def __init__(self, ws):
        self.ws = ws
        self.serial = itertools.count()
        self.sid = None
        self.events = []
        targets = self.command("Target.getTargets")["targetInfos"]
        target = next(t["targetId"] for t in targets if t["type"] == "page")
        self.sid = self.command("Target.attachToTarget", targetId=target, flatten=True)[
            "sessionId"
        ]
        self.command("Page.enable")
        self.command(
            "Emulation.setDeviceMetricsOverride",
            width=SIZE[0],
            height=SIZE[1],
            deviceScaleFactor=1,
            mobile=False,
        )

    def receive(self, deadline):
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("Browser did not reply")
        return json.loads(self.ws.recv(timeout=left))

    def command(self, method, **params):
        ident = next(self.serial)
        envelope = dict(id=ident, method=method, params=params)
        if self.sid:
            envelope["sessionId"] = self.sid
        self.ws.send(json.dumps(envelope))
        deadline = time.monotonic() + 8
        while True:
            reply = self.receive(deadline)
            if reply.get("id") == ident:
                if "error" in reply:
                    raise RuntimeError(reply["error"])
                return reply["result"]
            if reply.get("sessionId") == self.sid and reply.get("method") in (
                "Page.frameNavigated",
                "Page.loadEventFired",
            ):
                self.events.append(reply)

    def goto(self, url):
        self.events.clear()
        result = self.command("Page.navigate", url=url)
        if result.get("errorText"):
            raise RuntimeError(result["errorText"])
        deadline = time.monotonic() + 8
        seen = False
        while True:
            event = self.events.pop(0) if self.events else self.receive(deadline)
            if event.get("sessionId") != self.sid:
                continue
            if event.get("method") == "Page.frameNavigated":
                frame = event["params"]["frame"]
                seen |= frame["id"] == result["frameId"] and frame["url"] == url
            if seen and event.get("method") == "Page.loadEventFired":
                break

    def evaluate(self, expression):
        msg = self.command(
            "Runtime.evaluate",
            expression=expression,
            returnByValue=True,
            awaitPromise=True,
        )
        if msg.get("exceptionDetails"):
            raise RuntimeError(msg["exceptionDetails"].get("text", "Evaluation failed"))
        return msg["result"].get("value")

    def click(self, selector, point):
        x, y = point
        self.command("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        for phase in ("mousePressed", "mouseReleased"):
            self.command(
                "Input.dispatchMouseEvent",
                type=phase,
                x=x,
                y=y,
                button="left",
                clickCount=1,
            )

    def screenshot(self):
        return base64.b64decode(
            self.command("Page.captureScreenshot", format="png")["data"]
        )


class Servo:
    def __init__(self, base):
        self.base = base
        session = self.post("/session", {"capabilities": {"alwaysMatch": {}}})
        self.base += "/session/" + session["sessionId"]

    def post(self, path, obj):
        request = Request(
            self.base + path,
            data=json.dumps(obj).encode(),
            headers={"Content-Type": "application/json"},
        )
        with LOCAL.open(request, timeout=8) as response:
            return json.load(response)["value"]

    def goto(self, url):
        self.post("/url", {"url": url})

    def evaluate(self, expression):
        return self.post(
            "/execute/sync", {"script": "return " + expression, "args": []}
        )

    def click(self, selector, point):
        el = self.post("/element", {"using": "css selector", "value": selector})
        key = el["element-6066-11e4-a52e-4f735466cecf"]
        self.post(f"/element/{key}/click", {})

    def screenshot(self):
        with LOCAL.open(self.base + "/screenshot", timeout=8) as response:
            return base64.b64decode(json.load(response)["value"])


class Reference:
    def __init__(self, page):
        self.page = page
        page.set_default_timeout(5000)
        page.set_viewport_size({"width": SIZE[0], "height": SIZE[1]})

    def goto(self, url):
        self.page.goto(url)

    def evaluate(self, expression):
        return self.page.evaluate(expression)

    def click(self, selector, point):
        self.page.locator(selector).click()

    def screenshot(self):
        return self.page.screenshot()


@contextmanager
def launch(name):
    from websockets.sync.client import connect

    engine = "chromium" if name in ("playwright", "native") else name
    defaults = {"chromium": "chromium", "blood": "blood-browser", "servo": "servoshell"}
    binary = os.getenv(engine.upper() + "_BIN", defaults[engine])
    if name == "native":
        import shutil

        from playwright.sync_api import sync_playwright

        resolved = shutil.which(binary)
        if resolved is None:
            raise FileNotFoundError(binary)
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=resolved, chromium_sandbox=True)
            try:
                yield Reference(b.new_page())
            finally:
                b.close()
        return
    port = local_port()
    with tempfile.TemporaryDirectory(
        prefix="browser-lab-", ignore_cleanup_errors=True
    ) as profile:
        flags = [f"--remote-debugging-port={port}", "about:blank"]
        env = os.environ.copy()
        if engine == "servo":
            flags = [
                "--headless",
                f"--webdriver={port}",
                "--window-size=960x600",
                "--temporary-storage",
                "about:blank",
            ]
            env.update(
                XDG_RUNTIME_DIR=profile,
                LIBGL_ALWAYS_SOFTWARE="true",
                EGL_PLATFORM="surfaceless",
            )
        elif engine == "chromium":
            flags = [
                "--headless=new",
                "--disable-gpu",
                "--no-first-run",
                "--disable-extensions",
                "--disable-background-networking",
                "--disable-component-update",
                f"--user-data-dir={profile}",
            ] + flags
        else:
            env.update(HOME=profile, XDG_CONFIG_HOME=profile, XDG_CACHE_HOME=profile)
        with tempfile.TemporaryFile() as log:
            proc = subprocess.Popen(
                [binary, *flags],
                env=env,
                start_new_session=True,
                stdout=log,
                stderr=log,
            )
            try:
                base = f"http://127.0.0.1:{port}"
                endpoint = "/status" if engine == "servo" else "/json/version"
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline and proc.poll() is None:
                    try:
                        with LOCAL.open(base + endpoint, timeout=0.45) as response:
                            info = json.load(response)
                        if engine != "servo" or info["value"]["ready"]:
                            break
                    except OSError:
                        pass
                    time.sleep(0.04)
                else:
                    log.seek(0)
                    raise RuntimeError(
                        "Launch failed " + log.read()[-450:].decode(errors="replace")
                    )
                if engine == "servo":
                    driver = Servo(base)
                    try:
                        yield driver
                    finally:
                        with suppress(OSError):
                            LOCAL.open(
                                Request(driver.base, method="DELETE"), timeout=1
                            ).close()
                elif name == "playwright":
                    from playwright.sync_api import sync_playwright

                    with sync_playwright() as pw:
                        b = pw.chromium.connect_over_cdp(
                            info["webSocketDebuggerUrl"], timeout=5000
                        )
                        try:
                            yield Reference(b.contexts[0].pages[0])
                        finally:
                            b.close()
                else:
                    with connect(
                        info["webSocketDebuggerUrl"],
                        proxy=None,
                        compression=None,
                        max_size=32 * 1024 * 1024,
                        close_timeout=1,
                    ) as ws:
                        yield CDP(ws)
            finally:
                with suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGTERM)
                with suppress(subprocess.TimeoutExpired):
                    proc.wait(timeout=1)
                with suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
