"""Opt-in attempt log for the fixed local checkout. Auditing never runs an engine."""

import json
import math
from collections import Counter
from contextlib import contextmanager
from statistics import median
from time import perf_counter
from uuid import uuid4

from agent_browser.engines import MouseDispatchError
from agent_browser.run import example, execute

VISITS = range(-1, 6)  # Warm-up, then six measured visits per launch.
FORMAT = "checkout-attempts-v1"
STEPS = [
    {"step": 1, "text": "Empty"},
    {"step": 2, "click": "#choose"},
    {"step": 3, "text": "Selected River Bend"},
    {"step": 4, "click": "#save"},
    {"step": 5, "text": "Saved River Bend"},
]
PHASES = {
    "navigation": "navigation",
    "step:1": "ready",
    "step:2": "choose_lookup",
    "dispatch:2": "choose",
    "step:3": "selection_check",
    "step:4": "save_lookup",
    "dispatch:4": "save",
    "step:5": "confirmation",
    "step:6": "evidence",
    "ledger": "ledger_check",
}


def blocks(modes):
    for b in range(4):
        for order in range(len(modes)):
            yield b, order, modes[(b + order) % len(modes)]


def slots(modes):
    return [(b, o, e, v) for b, o, e in blocks(modes) for v in VISITS]


def durations(timeline, stop):
    marks = list(timeline.items())
    return {
        PHASES[key]: (end - start) * 1000
        for (key, start), (_, end) in zip(marks, marks[1:] + [(None, stop)])
        if key != "done"
    }


@contextmanager
def record(out, modes):
    """Flush starts before dispatch. Never resume, retry or hide a failed block."""
    run = uuid4().hex
    plan = slots(modes)
    next_slot = 0
    with (out / "attempts.jsonl").open("x") as stream:
        def emit(event, **data):
            line = dict(event=event, run=run, **data)
            print(json.dumps(line, allow_nan=False), file=stream, flush=True)

        emit("plan", format=FORMAT, modes=modes)

        def visit(browser, prefix, slot, launch_ms):
            nonlocal next_slot
            if slot != plan[next_slot] or prefix != f"{slot[0]}-{slot[3]}-{slot[2]}":
                raise ValueError("Unexpected checkout order")
            emit("start", slot=slot, launch_ms=launch_ms)
            next_slot += 1
            timeline, posts = {}, []
            ledger = None
            failure = None
            try:
                with example(posts=posts) as (spec, ledger):
                    try:
                        row, _ = execute(
                            browser, spec, out, prefix, ledger, timeline=timeline
                        )
                    except BaseException as exc:
                        # Preserve the dispatch boundary even if teardown also fails.
                        failure = (exc, perf_counter(), posts.copy(), bool(ledger))
                        raise
                if posts != ["received", "saved"] or row["steps"] != STEPS:
                    raise ValueError("Unexpected checkout effects or actions")
            except BaseException as exc:
                error, stop, at_error, seen = failure or (
                    exc, perf_counter(), posts.copy(), bool(ledger)
                )
                phase = next(reversed(timeline), None)
                # A transport timeout in a click or the following read cannot
                # establish non-delivery, even if the server is still empty.
                uncertain = phase in ("dispatch:2", "step:3", "dispatch:4", "step:5")
                if isinstance(error, MouseDispatchError):
                    uncertain = error.outcome == "indeterminate"
                fallback = "setup" if not phase else "postprocess"
                emit(
                    "finish", slot=slot,
                    status="indeterminate" if uncertain else "failed",
                    error=type(error).__name__, phase=PHASES.get(phase, fallback),
                    dispatch=error.outcome if isinstance(error, MouseDispatchError) else None,
                    phases_ms=durations(timeline, stop), posts_at_error=at_error,
                    record_at_error=seen,
                    posts=posts.copy(), record_seen=ledger == {"record": b"River Bend"},
                )
                raise
            emit(
                "finish", slot=slot, status="success", **row,
                phases_ms=durations(timeline, timeline["done"]),
                posts=posts.copy(), record_seen=ledger == {"record": b"River Bend"},
            )
            return dict(row, run=run)

        try:
            yield visit
        except BaseException as exc:
            for slot in plan[next_slot:]:
                emit("skipped", slot=slot)
            emit("aborted", error=type(exc).__name__)
            raise
        else:
            emit("complete")


def positive(value):
    return type(value) in (float, int) and 0 < value < math.inf


def p95(values):
    ordered = sorted(values)
    return ordered[math.ceil(len(ordered) * 0.95) - 1]


def check_task(row):
    if (
        row.get("pass", True) is not True or "error" in row
        or row.get("status", "success") != "success"
        or row.get("steps") != STEPS or not positive(row.get("task_ms"))
    ):
        raise ValueError("Invalid task observation")


def historical(rows, modes):
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("Invalid historical measurements")
    expected = [(b, e, v) for b, _, e, v in slots(modes) if v != -1]
    keys = [(r.get("round"), r.get("engine"), r.get("visit")) for r in rows]
    if keys != expected:
        raise ValueError("Missing, duplicate or reordered historical observations")
    for row in rows:
        check_task(row)
    return dict(
        source="historical", complete=True, measured=len(rows), scored=0,
        task_median_ms={
            e: median(r["task_ms"] for r in rows if r["engine"] == e) for e in modes
        },
        phases_ms=None, phases_p95_ms=None, attempted=None, posts=None,
    )


def summarize(events, modes, *, measurements=None):
    """Accept only an uninterrupted, complete schedule for timing comparisons."""
    events = iter(events)
    header = next(events, {})
    run = header.get("run") if isinstance(header, dict) else None
    if not isinstance(run, str) or not run or header != dict(
        event="plan", run=run, format=FORMAT, modes=modes
    ):
        raise ValueError("Invalid checkout plan")

    def read(slot=None, *, pending=False):
        event = next(events, {})
        if (
            not isinstance(event, dict) or event.get("run") != run
            or event.get("slot") != slot
            or (slot and any(type(x) is not type(y) for x, y in zip(event["slot"], slot)))
        ):
            if pending:
                raise ValueError(f"Unresolved attempt at {slot}. Do not replay")
            raise ValueError(f"Missing, duplicate, reordered or foreign observation at {slot}")
        return event

    counts, warmups = Counter(), Counter()
    valid = {engine: [] for engine in modes}
    observed = []
    stopped = False
    saved = 0
    for slot in slots(modes):
        key = list(slot)
        start = read(key)
        tally = warmups if slot[-1] == -1 else counts
        if start.get("event") == "skipped":
            stopped = True
            tally["skipped"] += 1
            continue
        if stopped or start.get("event") != "start" or not positive(start.get("launch_ms")):
            raise ValueError(f"Invalid start at {slot}")
        row = read(key, pending=True)
        status = row.get("status")
        if row.get("event") != "finish" or status not in (
            "success", "failed", "indeterminate"
        ):
            raise ValueError(f"Unresolved attempt at {slot}")
        saved += row.get("record_seen") is True
        tally[status] += 1
        if status != "success":
            stopped = True
            continue
        check_task(row)
        phases = row.get("phases_ms")
        if (
            row.get("record_seen") is not True or row.get("posts") != ["received", "saved"]
            or "posts_at_error" in row or "record_at_error" in row
            or not isinstance(phases, dict) or set(phases) != set(PHASES.values())
            or not all(type(t) in (float, int) and 0 <= t < math.inf for t in phases.values())
            or abs(sum(phases.values()) - row["task_ms"]) > 0.000501
        ):
            raise ValueError(f"Invalid save or timing at {slot}")
        if slot[-1] != -1:
            valid[slot[2]].append(row)
            b, _, engine, visit = slot
            observed.append(dict(
                run=run, round=b, engine=engine, visit=visit,
                file=f"{b}-{visit}-{engine}-6.png", launch_ms=start["launch_ms"],
                steps=row["steps"], task_ms=row["task_ms"],
            ))
    end = read()
    eof = object()
    if end.get("event") not in ("complete", "aborted") or next(events, eof) is not eof:
        raise ValueError("Invalid journal ending")
    complete = not stopped and end["event"] == "complete"
    if complete and measurements is None:
        raise ValueError("Missing measurements after journal close")
    if measurements is not None and (not complete or measurements != observed):
        raise ValueError("Measurements do not match this completed journal")
    result = dict(
        source=FORMAT, run=run, complete=complete, measured_slots=counts,
        attempted=sum(counts.values()) - counts["skipped"],
        warmups=warmups, records_seen_including_warmups=saved,
        scored=sum(map(len, valid.values())) if complete else 0,
    )
    if complete:
        result["task_median_ms"] = {
            e: median(r["task_ms"] for r in rows) for e, rows in valid.items()
        }
        for label, statistic in (("phases_ms", median), ("phases_p95_ms", p95)):
            result[label] = {
                e: {p: statistic(r["phases_ms"][p] for r in rows) for p in PHASES.values()}
                for e, rows in valid.items()
            }
    return result


def _events(stream):
    for line in stream:
        # json.loads accepts a final object torn just before its record delimiter.
        if not line.endswith("\n"):
            raise ValueError("Interrupted journal write")
        yield json.loads(line)


def audit(out, modes, *, rows=None):
    path = out / "attempts.jsonl"
    raw = out / "measurements.json"
    if not path.exists():
        if rows is not None:
            raise ValueError("Missing attempt journal")
        legacy = json.loads(raw.read_text())
        if isinstance(legacy, list) and any(isinstance(r, dict) and "run" in r for r in legacy):
            raise ValueError("Missing attempt journal")
        return historical(legacy, modes)
    # The collector publishes this second record only after journal close.
    # Its absence is normal on an abort, never on a scored comparison.
    measurements = None
    if raw.exists():
        text = raw.read_text()
        if not text.endswith("\n"):
            raise ValueError("Interrupted measurements write")
        measurements = json.loads(text)
        if not isinstance(measurements, list) or (rows is not None and rows != measurements):
            raise ValueError("Unexpected measurement rows")
    with path.open() as stream:
        return summarize(_events(stream), modes, measurements=measurements)
