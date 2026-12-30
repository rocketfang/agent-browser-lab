"""Launch only the three pinned processes and measure their full Darwin process trees."""
import contextlib
import ctypes
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import sys
import time

from cases import VIEWPORT
from inputs import ROOT, HERE, PACKAGES, source_hashes

sys.path.insert(0, str(ROOT / "flesh"))
from build import BROWSER_VERSION, OUTPUT, source_id  # noqa: E402
from client import Client, UsageV4, elapsed, instance  # noqa: E402
from fixture import require, strict_json  # noqa: E402

CORE = ROOT / "benchmarks/agent-loop/node_modules/playwright-core"
CACHE = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", Path.home() / "Library/Caches/ms-playwright"))
SHELL = CACHE / "chromium_headless_shell-1260/chrome-headless-shell-mac-arm64/chrome-headless-shell"
BROWSER = "161.0.8219.4"
PW = "1.66.1"
NODE = Path(shutil.which("node") or "/nonexistent").resolve()
# The first session stays verifiable after a new executable replaces dist/flesh.
# Historical digests are for offline scoring only. Never launch a mismatched binary.
PRE_SCROLL_SOURCE = "28797e4febc8851ce78ba6c09c2fb51ed391683e27f0ad9d811be8e3bbdb33b9"
PRE_SCROLL_BINARY = "bd9358494c549f01658ffa7958de0ea0e30ab494dee13e0d6b3116cc09af0bf3"
PRE_SCROLL_INPUTS = "a5abfefc104db6911270dd185af42ebcf3b663bbe8e402db1bd97f4cedf0e72b"
FLESH_SOURCE = "b118ebec98ec3acd262f7586c3aaed3d9bfbbf1c20a9eae1c4ebc3b93c4cdd79"
FLESH_SHA = "d527d03f5652ecb7710c61cbaa092f53ef4bf6ff09a47c824331762b9ece2525"
CHROME_SHA = "b2385885acf7cf1ce8623b8e47eb8512b148a5ba48faa821f2da0bbaad70fb3b"


def file_sha(path):
    import hashlib
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def versions():
    require(sys.platform == "darwin" and platform.machine() == "arm64", "Apple Silicon macOS required")
    require(file_sha(SHELL) == CHROME_SHA and file_sha(OUTPUT) == FLESH_SHA, "Review changed browser binary")
    version = subprocess.check_output([OUTPUT, "--version"], timeout=8, text=True).strip()
    require(source_id() == FLESH_SOURCE and version.endswith(f" {FLESH_SOURCE} grouped"),
            "Flesh must match the pinned source and profile")
    require(strict_json((CORE / "package.json").read_text())["version"] == PW, "Wrong Playwright")
    item = next(i for i in strict_json((CORE / "browsers.json").read_text())["browsers"]
                if i["name"] == "chromium-headless-shell")
    require((item["revision"], item["browserVersion"]) == ("1260", BROWSER), "Wrong shell revision")
    return dict(macOS=platform.mac_ver()[0], arch=platform.machine(), python=platform.python_version(),
                node=subprocess.check_output([NODE, "-v"], text=True).strip(), nodeSHA=file_sha(NODE),
                chromium=BROWSER, shellSHA=CHROME_SHA, playwright=PW, fleshSHA=FLESH_SHA,
                bloodBrowser=BROWSER_VERSION, source=source_id(), inputs=source_hashes(),
                packages={key: value[0] for key, value in PACKAGES.items()}, viewport=list(VIEWPORT))


def thermal():
    pressure = int(subprocess.check_output(["sysctl", "-n", "kern.memorystatus_vm_pressure_level"]))
    require(pressure == 1, "Stop for memory pressure")
    probe = shutil.which("macmon")
    if not probe:
        return dict(pressure=pressure)
    readings = strict_json(subprocess.check_output([probe, "pipe", "-s", "1", "-i", "300"], timeout=8))["temp"]
    cpu, gpu = (round(readings[k + "_temp_avg"], 1) for k in ("cpu", "gpu"))
    require(max(cpu, gpu) < 82, "Pause to cool before another launch")
    return dict(pressure=pressure, cpu=cpu, gpu=gpu)


def sample(proc, driver):
    lib = ctypes.CDLL("/usr/lib/libproc.dylib")
    # Chromium can be reaping a previous renderer at the instant the PID list is read.
    for _ in range(4):
        tree = subprocess.check_output(["/bin/ps", "-ax", "-o", "pid=,ppid="], text=True)
        parents = dict(tuple(map(int, row.split())) for row in tree.splitlines() if row.strip())
        require(parents.get(proc.pid) == os.getpid(), "Missing driver")
        family = {proc.pid}
        while True:
            children = {pid for pid, parent in parents.items() if parent in family} - family
            if not children:
                break
            family.update(children)
        parts = []
        for pid in sorted(family):
            path = ctypes.create_string_buffer(4096)
            usage = UsageV4()
            if lib.proc_pidpath(pid, path, len(path)) <= 0 or lib.proc_pid_rusage(pid, 4, ctypes.byref(usage)):
                break
            binary = Path(os.fsdecode(path.value))
            if pid == proc.pid:
                require(binary == (OUTPUT if driver == "flesh" else NODE).resolve(), "Wrong root process")
                role = "flesh" if driver == "flesh" else "node"
            elif binary == SHELL.resolve():
                role = "chromium"
            else:
                role = "child"
            parts.append(dict(kind=role, physical=usage.footprint, resident=usage.resident))
        else:
            require(len(parts) == 1 if driver == "flesh" else any(p["kind"] == "chromium" for p in parts),
                    "Unexpected process tree")
            return parts
    raise ValueError("Process tree unstable")


@contextlib.contextmanager
def node_instance(driver, origin, scratch):
    env = {"PATH": str(NODE.parent) + ":/usr/bin:/bin", "HOME": str(scratch), "TMPDIR": str(scratch),
           "XDG_CONFIG_HOME": str(scratch), "XDG_CACHE_HOME": str(scratch)}
    args = [NODE, HERE / "chromium.mjs", driver, SHELL, origin, *map(str, VIEWPORT)]
    start = time.perf_counter_ns()
    proc = subprocess.Popen(args, cwd=scratch, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            start_new_session=True)
    try:
        yield Client(proc), start
    finally:
        try:
            proc.stdin.close()
            proc.wait(timeout=9)
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
            proc.stdout.close()
        require(proc.returncode == 0, f"{driver} adapter exited {proc.returncode}")


@contextlib.contextmanager
def browser(driver, origin, run, scratch):
    health = thermal()
    if driver == "flesh":
        manager = instance(origin, "apps-" + run, "x".join(map(str, VIEWPORT)))
    else:
        manager = node_instance(driver, origin, scratch)
    with manager as (client, start):
        if driver == "flesh":
            client.initialize()
        else:
            info, _ = client.request("initialize")
            require(info["browser"] == BROWSER and info["mode"] == driver, "Wrong browser")
            require(info.get("playwright") == (PW if driver == "playwright" else None), "Wrong driver")
        ready = elapsed(start)
        yield client, dict(driver=driver, readyMs=ready, health=health)
