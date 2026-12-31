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
from collections import deque
from contextlib import contextmanager, suppress
from urllib.parse import urldefrag, urlsplit
from urllib.request import ProxyHandler, Request, build_opener

LOCAL = build_opener(ProxyHandler({}))
SIZE = (960, 600)


def local_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class MouseDispatchError(RuntimeError):
    """Describe the input boundary without claiming to know application state."""

    def __init__(self, phase, press_attempted, cause):
        self.phase = phase
        self.outcome = "indeterminate" if press_attempted else "before_press"
        super().__init__(f"{self.outcome} during {phase}. Do not replay. {cause}")


class CDPSession:
    """One attached target, with input pinned to the last verified navigation."""

    timeout = 8

    def __init__(self, ws):
        self.ws = ws
        self.serial = itertools.count()
        self.sid = None
        self.document = None
        self._press_attempted = False

    def attach(self):
        targets = self.command("Target.getTargets")["targetInfos"]
        target = next(t["targetId"] for t in targets if t["type"] == "page")
        self.sid = self.command("Target.attachToTarget", targetId=target, flatten=True)[
            "sessionId"
        ]
        self.command("Page.enable")
        self.command("Page.setLifecycleEventsEnabled", enabled=True)
        self.command("Network.enable")

    def receive(self, deadline):
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("Browser did not reply")
        return json.loads(self.ws.recv(timeout=left))

    def command(self, method, *, pending=None, **params):
        if method != "Input.dispatchMouseEvent":
            return self._request(method, pending=pending, **params)

        phase = params["type"]
        try:
            # A move or press can navigate the page before the next phase.
            self.check_document()
            if phase in ("mousePressed", "mouseReleased"):
                # A handler can save before either reply reaches us.
                self._press_attempted = True
            reply = self._request(method, **params)
            if phase == "mouseReleased":
                # Drain an intervening navigation even if the reply came first.
                self.check_document()
                self._press_attempted = False
            return reply
        except Exception as cause:
            # No cleanup release or retry. Require an explicit verified navigation.
            self.document = None
            raise MouseDispatchError(phase, self._press_attempted, cause) from cause

    def _request(self, method, *, pending=None, **params):
        ident = next(self.serial)
        envelope = dict(id=ident, method=method, params=params)
        if self.sid:
            envelope["sessionId"] = self.sid
        self.ws.send(json.dumps(envelope))
        deadline = time.monotonic() + self.timeout
        while True:
            reply = self.receive(deadline)
            if reply.get("id") == ident and reply.get("sessionId", self.sid) == self.sid:
                if "error" in reply:
                    raise RuntimeError(reply["error"])
                return reply["result"]
            if reply.get("sessionId") != self.sid:
                continue
            if pending is not None:
                # Commits and even the load can precede the navigation reply.
                if reply.get("method") in (
                    "Page.frameNavigated",
                    "Page.frameDetached",
                    "Page.navigatedWithinDocument",
                    "Page.lifecycleEvent",
                    "Network.requestWillBeSent",
                ):
                    pending.append(reply)
            elif self.document:
                self.check_event(reply)

    def root_frame(self):
        return self.command("Page.getFrameTree")["frameTree"]["frame"]

    def check_document(self, same_url=None):
        if not self.document:
            raise RuntimeError("No verified document for input")
        try:
            root = self.root_frame()
            identity = root["id"], root.get("loaderId")
            if identity != self.document or root.get("unreachableUrl"):
                raise RuntimeError("Document changed before input")
            if same_url and root["url"] + root.get("urlFragment", "") != same_url:
                raise RuntimeError("Same-document destination changed")
        except Exception:
            self.document = None
            raise

    def check_event(self, event):
        frame_id, loader = self.document
        method, p = event.get("method"), event.get("params", {})
        frame = p.get("frame", {})
        replaced = (
            method == "Page.frameNavigated"
            and frame.get("id") == frame_id
            and (frame.get("loaderId") != loader or frame.get("unreachableUrl"))
        )
        detached = method == "Page.frameDetached" and p["frameId"] == frame_id
        if replaced or detached:
            self.document = None
            raise RuntimeError("Verified document was replaced")

    def goto(self, url):
        self.document = None
        before = self.root_frame()
        pending = deque()
        result = self.command("Page.navigate", url=url, pending=pending)
        if result.get("errorText") or result.get("isDownload"):
            raise RuntimeError(result.get("errorText") or "Unexpected download")
        frame_id = result["frameId"]
        # Only a same-document navigation can inherit the previous loader.
        # It must also produce a matching within-document event and snapshot.
        same = "loaderId" not in result
        loader = before.get("loaderId") if same else result["loaderId"]
        if not frame_id or frame_id != before["id"] or not loader:
            raise RuntimeError("Unverified navigation identity")

        deadline = time.monotonic() + self.timeout
        destination = urldefrag(url).url
        committed = loaded = False
        while pending or not loaded:
            event = pending.popleft() if pending else self.receive(deadline)
            if event.get("sessionId") != self.sid:
                continue
            method, p = event.get("method"), event.get("params", {})
            if method == "Page.frameNavigated":
                frame = p["frame"]
                if frame["id"] != frame_id:
                    continue
                if (
                    same
                    or frame.get("loaderId") != loader
                    or frame.get("unreachableUrl")
                    or urldefrag(frame["url"]).url != destination
                ):
                    raise RuntimeError("Unexpected main document")
                committed = True
            elif p.get("frameId") != frame_id:
                continue
            elif method == "Page.frameDetached":
                raise RuntimeError("Main frame detached")
            elif method == "Page.navigatedWithinDocument" and same:
                if p["url"] != url:
                    raise RuntimeError("Unexpected same-document destination")
                loaded = True
            elif p.get("loaderId") == loader:
                if method == "Page.lifecycleEvent" and p["name"] == "load" and committed:
                    loaded = True
                elif (
                    method == "Network.requestWillBeSent"
                    and p.get("type") == "Document"
                    and "redirectResponse" in p
                    and not committed
                    and not same
                ):
                    # Follow only a proven redirect chain on the fixture origin.
                    source = urldefrag(p["redirectResponse"]["url"]).url
                    target = urldefrag(p["request"]["url"]).url
                    status = p["redirectResponse"].get("status")
                    if (
                        source != destination
                        or urlsplit(target)[:2] != urlsplit(url)[:2]
                        or status not in (301, 302, 303, 307, 308)
                    ):
                        raise RuntimeError("Unexpected navigation redirect")
                    destination = target

        self.document = (frame_id, loader)
        self.check_document(url if same else None)
        self._press_attempted = False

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


class CDP(CDPSession):
    def __init__(self, ws):
        super().__init__(ws)
        self.attach()
        self.command(
            "Emulation.setDeviceMetricsOverride",
            width=SIZE[0],
            height=SIZE[1],
            deviceScaleFactor=1,
            mobile=False,
        )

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
