"""Small independent MCP client used only by the native experiment."""
import contextlib
import ctypes
import json
import os
import select
import signal
import subprocess
import time

from build import OUTPUT, WORK
from fixture import require, strict_json

META = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientInfo": {"name": "loop", "version": "1"},
    "io.modelcontextprotocol/clientCapabilities": {},
}
LEGACY = {"protocolVersion": "2025-11-25", "clientInfo": META["io.modelcontextprotocol/clientInfo"],
          "capabilities": {}}


def elapsed(start):
    return round((time.perf_counter_ns() - start) / 1e6, 3)


class UsageV4(ctypes.Structure):
    """Darwin sys/resource.h rusage_info_v4. Omit unused counters by group."""
    _fields_ = [
        ("uuid", ctypes.c_ubyte * 16),
        ("cpu_wakeups_pageins_wired", ctypes.c_uint64 * 6),
        ("resident", ctypes.c_uint64),
        ("footprint", ctypes.c_uint64),
        ("timestamps_children_io_qos", ctypes.c_uint64 * 20),
        ("peak", ctypes.c_uint64),
        ("remaining", ctypes.c_uint64 * 6),
    ]


def process_sample(proc, *, executable=OUTPUT):
    """Check the kernel's path, not just the name displayed by ps."""
    buffer = ctypes.create_string_buffer(4096)
    lib = ctypes.CDLL("/usr/lib/libproc.dylib")
    require(lib.proc_pidpath(proc.pid, buffer, len(buffer)) > 0, "Cannot identify executable")
    require(os.fsdecode(buffer.value) == str(executable.resolve()), "Process path changed")
    ps = subprocess.check_output(["/bin/ps", "-ax", "-o", "pid=,ppid=,rss="], text=True)
    table = {pid: (parent, size) for pid, parent, size in (map(int, line.split()) for line in ps.splitlines())}
    require(proc.pid in table and table[proc.pid][0] == os.getpid(), "Missing MCP server")
    children = sum(parent == proc.pid for parent, _ in table.values())
    require(children == 0, "Unexpected subprocess")
    usage = UsageV4()
    require(lib.proc_pid_rusage(proc.pid, 4, ctypes.byref(usage)) == 0, "Cannot measure process footprint")
    return dict(flesh=table[proc.pid][1], children=children, harness=table[os.getpid()][1],
                footprint=usage.footprint / 1024, peakFootprint=usage.peak / 1024)


class Client:
    def __init__(self, proc):
        self.proc = proc
        self.sequence = 0
        self.pending = b""
        self.wire = ""
        self.sent = ""

    def request(self, method, params=None, *, notify=False, error=None, modern=False):
        self.sequence += 1
        message = {"jsonrpc": "2.0", "method": method}
        if not notify:
            message["id"] = f"{self.sequence:06}"
        if params is not None or modern:
            message["params"] = dict(params or {})
            if modern:
                message["params"]["_meta"] = META
        self.sent = json.dumps(message, separators=(",", ":"), ensure_ascii=False)
        payload = self.sent.encode() + b"\n"
        self.proc.stdin.write(payload)
        self.proc.stdin.flush()
        if notify:
            return
        reply, size = self.read()
        require(reply.get("jsonrpc") == "2.0" and reply.get("id") == message["id"], "Mismatched response")
        if error is not None:
            require(reply.get("error", {}).get("code") == error and "result" not in reply, "Wrong protocol error")
            return
        require("result" in reply and "error" not in reply, f"RPC rejected {method}: {reply.get('error')}")
        if modern:
            require(reply["result"].get("resultType") == "complete", "Missing modern resultType")
        return reply["result"], size

    def read(self):
        deadline = time.monotonic() + 15
        while b"\n" not in self.pending:
            ready = select.select([self.proc.stdout], [], [], max(0, deadline - time.monotonic()))[0]
            require(ready, "MCP timeout. Do not replay this request.")
            chunk = os.read(self.proc.stdout.fileno(), 65536)
            require(chunk, "Unexpected MCP shutdown")
            self.pending += chunk
            require(len(self.pending) <= 6 * 2**20, "Unbounded MCP output")
        line, self.pending = self.pending.split(b"\n", 1)
        self.wire = line.decode("utf-8")
        return strict_json(self.wire), len(line) + 1

    def initialize(self, expected_tools=("flesh_step", "flesh_screenshot", "flesh_read")):
        info, _ = self.request("initialize", LEGACY)
        require(info["protocolVersion"] == LEGACY["protocolVersion"] and info["serverInfo"]["name"] == "flesh"
                and info["serverInfo"]["version"] == "0.1.0" and info["capabilities"] == {"tools": {}},
                "Unexpected MCP identity")
        self.request("notifications/initialized", notify=True)
        tools, _ = self.request("tools/list")
        require(tuple(tool["name"] for tool in tools["tools"]) == expected_tools,
                "Unexpected MCP catalog")

    def texts(self, selectors, modern=False):
        result, size = self.request("tools/call", dict(name="flesh_read", arguments=dict(selectors=selectors)),
                                    modern=modern)
        content, = result["content"]
        require(content["type"] == "text", "Unexpected field type")
        answer = strict_json(content["text"])
        require(answer["ok"] is True and result["isError"] is False, f"Field read failed: {answer.get('error')}")
        validate_texts(answer["texts"], selectors)
        return answer["texts"], size

    def send(self, actions, observe, reset=False, modern=False, operation_id=None, selectors=None):
        arguments = dict(actions=actions, observe=observe, reset=reset)
        if selectors is not None:
            arguments["selectors"] = selectors
        if operation_id is not None:
            arguments["operationId"] = operation_id
        result, size = self.request("tools/call", dict(name="flesh_step", arguments=arguments), modern=modern)
        content, = result["content"]
        require(content["type"] == "text", "Unexpected output type")
        receipt = strict_json(content["text"])
        count = receipt["completed"]
        require(type(receipt["ok"]) is bool and receipt["ok"] is (not result["isError"]), "Inconsistent error")
        require(type(count) is int and 0 <= count <= len(actions), "Invalid prefix")
        if receipt["ok"]:
            require(count == len(actions), "Incomplete success")
            require((receipt["observation"] is None) == (observe == "none"), "Unexpected observation")
            if selectors is not None:
                validate_texts(receipt["texts"], selectors)
            else:
                require("texts" not in receipt, "Unexpected field read")
        else:
            require(receipt.get("retrySafe") is False and receipt.get("observation") is None, "Ambiguous failure")
            require("texts" not in receipt, "Partial fields after a failed action")
        receipt["bytes"] = size
        receipt["wire"] = self.wire
        return receipt


def validate_texts(texts, selectors):
    require(type(texts) is list and len(texts) == len(selectors)
            and all(t is None or (type(t) is str and len(t.encode()) <= 4096) for t in texts)
            and sum(len(t.encode()) for t in texts if t is not None) <= 65536,
            "Invalid ordered text results")


@contextlib.contextmanager
def instance(origin, slot, viewport=None):
    home = WORK / "isolation" / slot
    home.mkdir(parents=True, exist_ok=True)
    require(home.resolve() == home and not list(home.iterdir()), "Expected an empty working directory")
    # No installed tools, app data, account settings or environment-provided browser can help it.
    env = {"PATH": str(home / "absent"), "HOME": str(home), "TMPDIR": str(home),
           "XDG_CACHE_HOME": str(home), "XDG_CONFIG_HOME": str(home)}
    start = time.perf_counter_ns()
    args = [OUTPUT, "mcp", "--origin", origin]
    if viewport is not None:
        args.extend(["--viewport", viewport])
    proc = subprocess.Popen(args, cwd=home, env=env, start_new_session=True,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        yield Client(proc), start
    finally:
        try:
            proc.stdin.close()
            proc.wait(timeout=5)
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
            proc.stdout.close()
        require(proc.returncode == 0, f"Server exit {proc.returncode}")
        require(not list(home.iterdir()), "Unexpected runtime files in isolation directory")
