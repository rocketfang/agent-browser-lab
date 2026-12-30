"""Case-isolated loopback site. The oracle uses the final ledger, never the HTTP receipt."""
from contextlib import contextmanager
import html
import http.server
import json
import secrets
import socket
import threading
import time

from cases import APPS, FRAMEWORK, GESTURES, fixture
from inputs import WEB, encode, sha


def page(app, task):
    assets = ""
    if app == "notes":
        assets += '<link rel="stylesheet" href="codemirror.css">'
    if app in FRAMEWORK:
        assets += f'<script src="{FRAMEWORK[app]}"></script>'
    module = ' type="module"' if app == "calendar" else ""
    kind = "gesture" if app in GESTURES else app
    ready = '<h2 id="ready"></h2>' if kind == "gesture" else ""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>Field office / {app}</title><meta name="viewport" content="width=device-width, initial-scale=1">
{assets}<link rel="stylesheet" href="app.css"></head><body>
<header><strong>Field office</strong><div>Assignment <span id="job">{html.escape(task)}</span></div></header>
<main>{ready}<div id="app"></div><output id="receipt"></output><small id="saved"></small>
<output id="problem"></output></main><script src="app.js"></script>
<script{module} src="{kind}.js"></script></body></html>""".encode()


class Case:
    def __init__(self, app, seed, lag, fault):
        self.app, self.seed, self.lag, self.fault = app, seed, lag, fault
        self.key = secrets.token_hex(16)
        if app in (*APPS, "address"):
            self.data, job, *_ = fixture(app, seed)
        else:
            self.data, job = {}, app
        self.html = page(app, job)
        self.log = dict(visits=0, loads=0, quotes=[], submitted=[], writes=[], reads=0, leaked=False, errors=[])
        self.lock = threading.Lock()
        self.fetched = []

    def api(self, method, path, body):
        log = self.log
        if path == "data" and method == "GET":
            log["loads"] += 1
            return 200, self.data
        if path == "quote" and method == "POST":
            log["quotes"].append(body)
            ok = body.get("code") == "SPRING" and body.get("quantity") == 2
            return 200, dict(discount=525 if ok else 0, accepted=ok)
        if path == "commit" and method == "POST":
            log["submitted"].append(body)
            if self.fault == "conflict":
                return 409, dict(ok=False, reason="Version conflict")
            log["writes"].append(dict(body, id="OTHER") if self.fault == "wrong" else body)
            if self.fault == "duplicate":
                log["writes"].append(body)
            if self.fault == "postsave":
                return 503, dict(ok=False, reason="Receipt unavailable")
            return 201, dict(ok=True)
        if path == "read" and method == "GET" and log["writes"]:
            log["reads"] += 1
            # The wrong-write challenge lies to the client on purpose.
            value = log["submitted"][-1] if self.fault == "wrong" else log["writes"][-1]
            return 200, dict(value=value, number=self.seed)
        log["errors"].append("bad-api")
        return 400, {}


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def setup(self):
        super().setup()
        self.connection.settimeout(12)
        self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    def log_message(self, *_):
        pass

    def reply(self, status, body=b"", mime="text/plain", cookie=False):
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        if cookie:
            self.send_header("Set-Cookie", "visit=1; Path=/; HttpOnly; SameSite=Lax")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def respond(self):
        parts = self.path.split("/")
        if self.path == "/favicon.ico":
            return self.reply(204)
        case = self.server.cases.get(parts[1]) if len(parts) == 3 else None
        if case is None or self.headers.get("Host") != self.server.origin[7:]:
            self.close_connection = True
            return self.reply(404)
        path = parts[-1]
        if self.command == "GET":
            if not path:
                with case.lock:
                    if case.log["visits"] == 0 and self.headers.get("Cookie"):
                        case.log["leaked"] = True
                    case.log["visits"] += 1
                return self.reply(200, case.html, "text/html", True)
            if path in self.server.assets:
                with case.lock:
                    case.fetched.append(path)
                content = "text/css" if path.endswith(".css") else "text/javascript"
                return self.reply(200, self.server.assets[path], content)
            if path == "child":
                return self.reply(200, b"""<!doctype html><button id="pick">Choose</button>
<script>document.getElementById('pick').onclick=()=>parent.postMessage('chosen',location.origin);
parent.postMessage('loaded',location.origin)</script>""", "text/html")
            if path == "popup":
                return self.reply(200, b"<!doctype html><script>opener.postMessage('chosen',location.origin)</script>",
                                  "text/html")
        body = None
        if self.command == "POST":
            size = int(self.headers.get("Content-Length", "-1"))
            if not 0 < size < 8192:
                self.close_connection = True
                return self.reply(400)
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                return self.reply(400)
        if case.lag:
            time.sleep(case.lag / 1000)  # Service cost per API call, never an automation wait.
        with case.lock:
            status, payload = case.api(self.command, path, body)
        self.reply(status, encode(payload), "application/json")

    def safe_respond(self):
        try:
            self.respond()
        except (ConnectionResetError, BrokenPipeError):
            self.close_connection = True

    do_GET = safe_respond
    do_POST = safe_respond


class Site(http.server.ThreadingHTTPServer):
    daemon_threads = False
    request_queue_size = 32

    def __init__(self, runtimes):
        super().__init__(("127.0.0.1", 0), Handler)
        self.origin = f"http://127.0.0.1:{self.server_port}"
        self.cases = {}
        self.assets = {p.name: p.read_bytes() for p in WEB.iterdir() if p.suffix in (".css", ".js")}
        if self.assets.keys() & runtimes.keys():
            raise ValueError("Conflicting scripts")
        self.assets.update(runtimes)
        self.errors = 0

    def handle_error(self, request, client_address):
        self.errors += 1

    def case(self, app, seed, lag=0, fault=""):
        case = Case(app, seed, lag, fault)
        if case.key in self.cases:
            raise ValueError("Duplicate case")
        self.cases[case.key] = case
        return case, f"{self.origin}/{case.key}/"

    def manifest(self):
        return {key: sha(value) for key, value in self.assets.items()}


@contextmanager
def serve(assets):
    with Site(assets) as site:
        thread = threading.Thread(target=site.serve_forever, args=(0.05,))
        thread.start()
        try:
            yield site
        finally:
            site.shutdown()
            thread.join()
