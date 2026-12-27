"""A small supervisor for three drivers. Input and output contain only synthetic data."""

import argparse
import csv
import json
import math
import os
import random
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent
TASKS = ("sparse", "dense", "spa")
DRIVERS = ("batch", "node", "cpp")
ENGINES = ("blood", "chromium")


def request(task, block, i):
    """Construct the requested order and an independent answer, including nulls."""
    rng = random.Random(74213 + 1003 * block + i)
    rev = i + 1 if task == "spa" else 0
    keys = list(range(64))
    rng.shuffle(keys)
    absent = [k for k in keys if k % 13 == (7 - 3 * rev) % 13]
    present = [k for k in keys if k not in absent]
    if task == "sparse":
        keys = [absent[0], present[0]] if i % 3 == 1 else present[:2]
    if task == "spa":
        keys = present[:10] + absent[:2]
        rng.shuffle(keys)
    seed = 351 + 41 * block
    values = [
        None
        if k in absent
        else f"Row {k} · group {rev} · {(803 + 73 * k + 29 * seed + 211 * rev) % 10007}"
        for k in keys
    ]
    return {"version": rev, "keys": keys}, values


def wire(obj):
    return (json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


def configuration(binary, mode, block, folder):
    source = (
        (ROOT / "fixture.html").read_text().replace("__SEED__", str(351 + 41 * block))
    )
    source = source.replace("__STRESS__", "false")
    setup = (
        "(()=>{document.open();document.write("
        + json.dumps(source)
        + ");document.close();"
        "return document.getElementById('grid')?.dataset.version==='0'?'ready':'bad'})()"
    )
    flags = [
        "--remote-debugging-pipe",
        "--no-startup-window",
        "--headless=new",
        "--disable-dev-shm-usage",
        "--no-first-run",
        "--disable-background-networking",
        "--disable-extensions",
        "--disable-sync",
        "--disable-component-update",
        "--no-default-browser-check",
        "--disable-default-apps",
        "--disable-gpu",
        "--disable-popup-blocking",
        "--disable-renderer-backgrounding",
        "--disable-background-timer-throttling",
        "--disable-breakpad",
        "--disable-crash-reporter",
        "--window-size=960,720",
        "--user-data-dir=" + folder + "/profile",
    ]
    return wire(
        dict(
            mode=mode,
            bin=binary,
            args=flags,
            setup=setup,
            reads=(ROOT / "reads.js").read_text().strip(),
            barrier=(ROOT / "barrier.js").read_text().strip(),
        )
    )


def session(engine, binary, driver, task, block, warm):
    requests = [
        (wire(q), expected)
        for q, expected in (request(task, block, i) for i in range(warm + 1))
    ]
    cmd = ["out/client"] if driver == "cpp" else ["node", "driver.cjs"]
    record = dict(engine=engine, mode=driver, work=task, round=block, results=[])
    with tempfile.TemporaryDirectory() as tmp:
        init = configuration(binary, driver, block, tmp)
        env = dict(
            os.environ, HOME=tmp, TMPDIR=tmp, XDG_CONFIG_HOME=tmp, XDG_CACHE_HOME=tmp
        )
        for k in list(env):
            if k.upper().endswith("_PROXY") or k in (
                "DISPLAY",
                "WAYLAND_DISPLAY",
                "DBUS_SESSION_BUS_ADDRESS",
                "XDG_RUNTIME_DIR",
                "DEBUG",
            ):
                del env[k]
        start = time.perf_counter_ns()
        with subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env=env,
            cwd=ROOT,
            start_new_session=True,
        ) as child:

            def send(data):
                child.stdin.write(data)
                child.stdin.flush()

            try:
                signal.alarm(40)
                send(init)
                if json.loads(child.stdout.readline()) != "ready":
                    raise RuntimeError("Page failed to start")
                for i, (payload, expected) in enumerate(requests):
                    sent = time.perf_counter_ns()
                    send(payload)
                    result = child.stdout.readline()
                    end = time.perf_counter_ns()
                    values = json.loads(result)
                    if values != expected:
                        raise ValueError(
                            f"{engine}/{driver}/{task} wrong answer on call {i}"
                        )
                    if i == 0:
                        record["cold_ms"] = (end - start) / 1e6
                    record["results"].append(dict(ms=(end - sent) / 1e6, values=values))
                send(wire({"close": True}))
                child.stdin.close()
                if child.wait(timeout=10):
                    raise RuntimeError("Driver failed during close")
            except BaseException:
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                raise
            finally:
                signal.alarm(0)
    return record


def validate(record):
    key = record["engine"], record["mode"], record["work"], record["round"]
    if key[0] not in ENGINES or key[1] not in DRIVERS or key[2] not in TASKS:
        raise ValueError(f"Unknown record {key}")
    if len(record["results"]) < 2 or key[3] < 1:
        raise ValueError(f"Missing requests {key}")
    for i, response in enumerate(record["results"]):
        _, expected = request(key[2], key[3], i)
        if response["values"] != expected:
            raise ValueError(f"Bad answer {key}, request {i}")
    for t in [record["cold_ms"]] + [r["ms"] for r in record["results"]]:
        if not math.isfinite(t) or t <= 0:
            raise ValueError(f"Invalid timing {key}")
    return key


def summarize(records):
    seen = set()
    cells = defaultdict(list)
    for record in records:
        key = validate(record)
        if key in seen:
            raise ValueError(f"Duplicate session {key}")
        seen.add(key)
        cells[key[:3]].append(record)
    if not cells:
        raise ValueError("No data")
    for engine in {key[0] for key in seen}:
        blocks = [key[3] for key in seen if key[0] == engine]
        counts = Counter(
            len(x["results"])
            for k, group in cells.items()
            if k[0] == engine
            for x in group
        )
        if len(counts) != 1 or len(blocks) != max(blocks) * len(TASKS) * len(DRIVERS):
            raise ValueError("Incomplete or unmatched sessions for " + engine)
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow(
        [
            "engine",
            "driver",
            "task",
            "launches",
            "warm_n",
            "cold_ms",
            "warm_ms",
            "warm_p95_ms",
        ]
    )
    for cell, group in sorted(cells.items()):
        cold = [x["cold_ms"] for x in group]
        warm = sorted(y["ms"] for x in group for y in x["results"][1:])
        out.writerow(
            [
                *cell,
                len(group),
                len(warm),
                round(median(cold), 6),
                round(median(warm), 6),
                round(warm[math.ceil(0.95 * len(warm)) - 1], 6),
            ]
        )


def expired(*_):
    raise TimeoutError("Driver response deadline exceeded")


def run(opts):
    if len(os.sched_getaffinity(0)) != 1 or {n for _, n in socket.if_nameindex()} != {
        "lo"
    }:
        raise SystemExit("Use run.sh in a disconnected namespace on one CPU")
    signal.signal(signal.SIGALRM, expired)
    if opts.blocks < 1 or opts.warm < 1:
        raise SystemExit("Positive blocks and warm calls required")
    selected = ENGINES if opts.engine == "both" else [opts.engine]
    binaries = {}
    for e in selected:
        var = e.upper() + "_BIN"
        path = os.getenv(var) or shutil.which(
            "blood-browser" if e == "blood" else "chromium"
        )
        if not path or not os.access(path, os.X_OK):
            raise SystemExit(f"Set {var} to a browser executable")
        binaries[e] = str(Path(path).resolve())
    for block in range(1, opts.blocks + 1):
        for task in TASKS:
            for engine in selected if block % 2 else selected[::-1]:
                first = (block - 1) % len(DRIVERS)
                for mode in DRIVERS[first:] + DRIVERS[:first]:
                    row = session(
                        engine, binaries[engine], mode, task, block, opts.warm
                    )
                    validate(row)
                    print(
                        json.dumps(row, ensure_ascii=False, separators=(",", ":")),
                        flush=True,
                    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    live = sub.add_parser("run")
    live.add_argument("--blocks", type=int, default=3)
    live.add_argument("--warm", type=int, default=12)
    live.add_argument("--engine", choices=(*ENGINES, "both"), default="both")
    report = sub.add_parser("verify")
    report.add_argument("data", type=Path)
    args = parser.parse_args()
    if args.command == "run":
        run(args)
    else:
        with args.data.open() as source:
            summarize(json.loads(line) for line in source)
