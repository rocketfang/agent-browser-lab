"""The original local app, served from a separate Python process from Flesh."""
import contextlib
import hashlib
import http.server
import json
import math
from pathlib import Path
import socket
import threading
import uuid

LAB = Path(__file__).resolve().parents[1] / "benchmarks/agent-loop"
FIXTURE = "92a77a4600d4cb4a0887bdb0be9512ac420372b019ee4dd5448fdd35f819ccc4"
EXPECTED = "River Bend"
TITLE = "Assignments"


def require(ok, failure):
    if not ok:
        raise ValueError(failure)


def strict_json(raw):
    """Reject ambiguous wire records before interpreting their contents."""
    def distinct(pairs):
        result = dict(pairs)
        require(len(result) == len(pairs), "Duplicate JSON key")
        return result

    def finite(text):
        value = float(text)
        require(math.isfinite(value), "Nonfinite JSON number")
        return value

    return json.loads(raw, object_pairs_hook=distinct, parse_float=finite, parse_constant=finite)


def original_page():
    source = (LAB / "fixture.mjs").read_bytes()
    require(hashlib.sha256(source).hexdigest() == FIXTURE, "Review changed fixture before comparing")
    page = source.split(b"const page = " + bytes([96]), 1)[1].split(bytes([96]) + b";", 1)[0]
    require(b"\\" not in page and b"$" + b"{" not in page, "Fixture needs template interpretation")
    return page


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self):
        super().setup()
        self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    def log_message(self, *_):
        pass

    def reply(self, status, body=b"", kind="text/plain"):
        self.send_response(status)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def handle_case(self):
        parts = self.path.split("/")
        case = self.server.cases.get(parts[1]) if len(parts) == 3 else None
        if case is None:
            return self.reply(404)
        action = parts[2]
        if self.command == "GET" and action == "":
            case["visits"] += 1
            case["cookie"] |= bool(self.headers.get("Cookie"))
            return self.reply(200, self.server.page, "text/html")
        if self.command == "POST" and action == "write":
            size = int(self.headers.get("Content-Length", "-1"))
            if not 0 <= size <= 2048:
                self.close_connection = True
                return self.reply(400)
            submitted = self.rfile.read(size).decode()
            case["submitted"].append(submitted)
            case["writes"].append("Other site" if case["fault"] == "wrong" else submitted)
            if case["fault"] == "duplicate":
                case["writes"].append(submitted)
            return self.reply(201)
        if self.command == "GET" and action == "read":
            case["reads"] += 1
            value = EXPECTED if case["fault"] == "wrong" else (case["writes"] or ["Missing"])[-1]
            return self.reply(200, value.encode())
        return self.reply(404)

    do_GET = handle_case
    do_POST = handle_case


class Site(http.server.ThreadingHTTPServer):
    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.origin = f"http://127.0.0.1:{self.server_port}"
        self.cases = {}
        self.page = original_page()

    def issue(self, fault):
        key = str(uuid.uuid4())
        # Keep a unique ledger identifier without storing a live navigation URL.
        case = dict(caseId=hashlib.sha256(key.encode()).hexdigest(), fault=fault,
                    submitted=[], writes=[], reads=0, visits=0, cookie=False)
        self.cases[key] = case
        return f"{self.origin}/{key}/", case


@contextlib.contextmanager
def serve():
    with Site() as site:
        thread = threading.Thread(target=site.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            yield site
        finally:
            site.shutdown()
            thread.join()
