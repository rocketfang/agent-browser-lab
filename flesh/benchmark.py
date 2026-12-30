"""Drive and verify the five-mode experiment using only Python's standard library."""
import argparse
import contextlib
import datetime
import gzip
import hashlib
import json
from pathlib import Path
import platform
import signal
import subprocess
import time

from build import BROWSER_REV, BROWSER_VERSION, DRIVER_REV, OUTPUT, PROFILES, sha, source_id
from client import elapsed, instance, process_sample
from fixture import FIXTURE, require, serve, strict_json
from verify import CHOICE, FAULTS, MODES, apply, button, check_trial, order, paired, q, summarize, verify

STEPS = [
    {"op": "click", "selector": "#choose"},
    {"op": "expectText", "selector": "#state", "value": "Selected River Bend"},
    {"op": "click", "selector": "#save"},
    {"op": "expectText", "selector": "#state", "value": "Saved River Bend"},
]
DECOY = {"op": "click", "selector": "#others button:first-child"}


def harness_id():
    digest = hashlib.sha256()
    for name in ("benchmark.py", "fixture.py", "client.py", "verify.py"):
        digest.update(Path(__file__).with_name(name).read_bytes())
    return digest.hexdigest()


def normal():
    pressure = subprocess.check_output(["/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level"])
    require(pressure.strip() == b"1", "Memory pressure is elevated")


def save(output, data):
    with output.open("xb") as stream:
        stream.write(gzip.compress(json.dumps(data, separators=(",", ":"), allow_nan=False).encode(), mtime=0))


@contextlib.contextmanager
def experiment(data, output):
    """Retain a diagnostic ledger on interruption. A failed trial is never retried."""
    partial = output.with_name(output.name.removesuffix(".json.gz") + ".partial.json.gz")
    require(not partial.exists() and not partial.is_symlink(), "Preserve earlier incomplete runs")

    def interrupt(*_):
        raise InterruptedError("Experiment stopped")

    previous = signal.signal(signal.SIGTERM, interrupt)
    site = None
    try:
        with serve() as site:
            yield site
        require(data["binary"] == sha(OUTPUT) and data["source"] == source_id()
                and data["harness"] == harness_id(), "Inputs changed during the run")
        verify(data)
        save(output, data)
    except BaseException as error:
        if site and site.cases:
            # Each site URL was unique. Include even the case that never
            # returned a receipt, without recording the URL or a retry plan.
            save(partial, dict(incomplete=True, reason=type(error).__name__, results=data,
                               ledgers=list(site.cases.values())))
            print("Stopped. Inspect the incomplete ledgers before any further work.", partial, flush=True)
        raise
    finally:
        signal.signal(signal.SIGTERM, previous)


def observe(client):
    result = client.send([], "full")
    require(result["ok"] and result["observation"]["kind"] == "full", "Full read failed")
    return result["observation"]


def trial(client, site, mode, fault=None):
    url, case = site.issue(fault)
    row = {"arm": mode, "trace": []}
    before = time.perf_counter_ns()
    opened = client.send([{"op": "goto", "url": url}, {"op": "expectText", "selector": "#state", "value": "Empty"}],
                         "full", reset=True)
    row["openMs"] = elapsed(before)
    require(opened["ok"], f"Failed to open fresh page {opened.get('error')}")
    row["initial"] = opened["observation"]
    state = apply(None, row["initial"])
    actions = STEPS
    if fault == "partial":
        actions = [*STEPS, {"op": "click", "selector": "#missing"}, DECOY]
    if fault == "stale":
        _, key = button(state, CHOICE)
        row["pinned"] = key
        row["moved"] = client.send([{"op": "click", "selector": "#rotate"}], "delta")["observation"]
        moved = apply(state, row["moved"])
        row["moveAudit"] = observe(client)
        require(moved[1] == apply(None, row["moveAudit"])[1] and button(moved, CHOICE)[1] == key, "Lost target")
        state = apply(None, row["moveAudit"])
        actions = [{"op": "click", "selector": "#replace"}, {"op": "click", "ref": key}, DECOY]
    grouping, kind = mode.split("-")
    groups = [[item] for item in actions] if grouping == "step" else [actions]
    before = time.perf_counter_ns()
    for index, group in enumerate(groups):
        answer = client.send(group, kind, operation_id=f"{case['caseId']}-{index}")
        row["trace"].append(dict(sent=len(group), request=client.sent, actions=group, observe=kind, **answer))
        if not answer["ok"]:
            break  # Never repeat the prefix, the failing action, or a write of unknown outcome.
        if kind != "none":
            state = apply(state, answer["observation"])
    row["actionMs"] = elapsed(before)
    # Inspect even an unobserved batch. Keep this read outside the timer.
    row["audit"] = observe(client)
    row.update(case)
    check_trial(row, fault)
    return row


def run(output):
    require(platform.system() == "Darwin" and platform.machine() == "arm64", "Apple Silicon macOS only")
    require(not output.exists() and not output.is_symlink() and output.name.endswith(".json.gz"), "Use a fresh .json.gz path")
    normal()
    version = subprocess.check_output([OUTPUT, "--version"], text=True, timeout=5).strip()
    profile = version.split()[-1]
    require(profile in PROFILES and
            version == f"flesh 0.1.0 (Blood Browser {BROWSER_VERSION}) {source_id()} {profile}",
            "Executable does not match the working source and engine")
    data = dict(version=4, platform="darwin-arm64", blocks=4, source=source_id(), binary=sha(OUTPUT),
                engine=BROWSER_REV, profile=profile, delta=DRIVER_REV, fixture=FIXTURE, harness=harness_id(),
                started=datetime.datetime.now(datetime.timezone.utc).isoformat(), launches=[], rows=[], probes=[])
    normal()
    with experiment(data, output) as site:
        collect(data, site)


def collect(data, site, *, session=instance, sample=process_sample):
    """Use the exact same sequence, timing boundaries and audits for each driver build."""
    for block in range(4):
        normal()
        with session(site.origin, f"block-{block}") as (client, start):
            client.initialize()
            warmup = trial(client, site, "batch-none")
            data["launches"].append(dict(block=block, firstSaveMs=elapsed(start),
                                         rssKiB=sample(client.proc), warmup=warmup))
            for b, visit, mode in order():
                if b != block:
                    continue
                normal()
                row = trial(client, site, mode)
                data["rows"].append(dict(block=b, visit=visit, rssKiB=sample(client.proc), **row))
            if block == 0:
                for mode in MODES:
                    for fault in FAULTS:
                        normal()
                        data["probes"].append(trial(client, site, mode, fault))
            data["launches"][-1]["finalKiB"] = sample(client.proc)
        print(f"Block {block + 1} closed. Verified {len(data['rows'])} saves and {len(data['probes'])} probes.", flush=True)
    # Include late writes, even to an earlier case or after a page reset.
    cases = [case for case in site.cases.values()]
    rows = []
    for block in range(4):
        rows.append(data["launches"][block]["warmup"])
        rows.extend(r for r in data["rows"] if r["block"] == block)
        if block == 0:
            rows.extend(data["probes"])
    for row, case in zip(rows, cases, strict=True):
        row.update(case)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["run", "verify"])
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    if args.operation == "run":
        run(args.evidence)
    with gzip.open(args.evidence, "rt", encoding="utf-8") as stream:
        data = strict_json(stream.read())
    require(not data.get("incomplete"), "Incomplete experiment. Inspect the ledgers without replaying requests.")
    print(json.dumps(summarize(data), indent=2))
    print("Matched differences in favor of batch-delta", json.dumps(paired(data["rows"]), indent=2))
    print("Verified 100 saves, four warmups and 20 probes.")
    print("Blood Browser profile", data["profile"])
    print("First verified save from launch, median ms", q(entry["firstSaveMs"] for entry in data["launches"]))
    print("Maximum physical footprint MiB before shutdown",
          max(launch["finalKiB"]["peakFootprint"] for launch in data["launches"]) / 1024)
    print("Source matches", source_id() == data["source"], "harness matches", harness_id() == data["harness"])
    if OUTPUT.is_file():
        print("Local executable matches", sha(OUTPUT) == data["binary"])


if __name__ == "__main__":
    main()
