"""No browsers, sockets, real timeouts, image decoding or result files."""

import io
import json
import unittest
from contextlib import contextmanager, nullcontext, redirect_stdout
from itertools import count
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from agent_browser import run
from agent_browser.engines import SIZE, MouseDispatchError
from benchmarks.checkout import journal, measure


MODES = ["native", "blood"]


def saved(journal_text, raw_text):
    """Independent in-memory files for testing the two scoring entry points."""
    out = MagicMock()
    log, raw, other = MagicMock(), MagicMock(), MagicMock()
    log.exists.return_value = journal_text is not None
    raw.exists.return_value = raw_text is not None
    log.open.side_effect = lambda: io.StringIO(journal_text)
    raw.read_text.return_value = raw_text
    other.exists.return_value = False
    files = {"attempts.jsonl": log, "measurements.json": raw}
    out.__truediv__.side_effect = lambda name: files.get(name, other)
    return out


class CheckoutJournal(unittest.TestCase):
    def capture(self, fault=None):
        # Use the actual collector and action loop. Only the I/O edges are fake.
        browser, directory, stream = MagicMock(), MagicMock(), io.StringIO()
        log, raw, png_file = MagicMock(), MagicMock(), MagicMock()
        files = {"attempts.jsonl": log, "measurements.json": raw}
        directory.__truediv__.side_effect = lambda name: files.get(name, png_file)
        raw_stream = io.StringIO()
        raw.open.return_value = nullcontext(raw_stream)

        @contextmanager
        def writer(mode):
            self.assertEqual(mode, "x")
            yield stream
            if fault == "log_close":
                raise OSError("close failed")

        log.open.side_effect = writer
        timer = count()
        clock = SimpleNamespace(
            perf_counter=lambda: next(timer) / 1000, monotonic=lambda: 0
        )
        saves = 0

        @contextmanager
        def fixture(*, posts):
            nonlocal saves
            ledger = {}
            steps = [
                {"expect": "#state", "text": "Empty"},
                {"click": "#choose"},
                {"expect": "#state", "text": "Selected River Bend"},
                {"click": "#save"},
                {"expect": "#state", "text": "Saved River Bend"},
                {"screenshot": True},
            ]
            target = {"count": 1, "ready": True, "point": [1, 2]}
            reads = [
                list(SIZE),
                *[dict(target, visible=True, text=s.get("text")) for s in steps[:-1]],
            ]
            if fault == "confirmation" and saves == 2:
                reads[-1] = KeyboardInterrupt()
            browser.evaluate.side_effect = reads

            def click(selector, point):
                nonlocal saves
                if selector != "#save":
                    return
                saves += 1
                if saves == 3 and fault == "pre":
                    raise MouseDispatchError("mouseMoved", False, RuntimeError())
                posts.append("received")
                if saves == 3 and fault == "partial":
                    raise KeyboardInterrupt()
                if saves == 3 and fault == "late":
                    raise TimeoutError("no acknowledgment")
                ledger["record"] = b"River Bend"
                posts.append("saved")
                if saves == 3 and fault == "duplicate":
                    posts.append("received")

            browser.click.side_effect = click
            try:
                yield dict(url="http://127.0.0.1/", steps=steps), ledger
            finally:
                if saves == 3 and fault == "fixture_close":
                    raise KeyboardInterrupt()
                if saves == 3 and fault == "late":
                    ledger["record"] = b"River Bend"
                    posts.append("saved")

        @contextmanager
        def engine(name):
            yield browser
            if fault == "engine_close" and saves == 56:
                raise KeyboardInterrupt()

        with (
            patch.object(measure, "launch", side_effect=engine) as launch,
            patch.object(journal, "example", fixture),
            patch.object(measure, "example", side_effect=AssertionError("real fixture")),
            patch.object(run, "time", clock),
            patch.object(journal, "perf_counter", clock.perf_counter),
            patch.object(measure, "perf_counter", clock.perf_counter),
            patch.object(run.Image, "open") as png,
            redirect_stdout(io.StringIO()),
        ):
            png.return_value.__enter__.return_value.size = SIZE
            browser.screenshot.return_value = b"mock"
            if fault == "launch":
                launch.side_effect = OSError("offline")
            if fault:
                with self.assertRaises((OSError, ValueError, MouseDispatchError, KeyboardInterrupt)):
                    measure.collect(directory, MODES, capture=True)
                final = fault in ("log_close", "engine_close")
                self.assertEqual(saves, 56 if final else (0 if fault == "launch" else 3))
                self.assertEqual(launch.call_count, 8 if final else 1)
                raw.open.assert_not_called()
            else:
                rows = measure.collect(directory, MODES, capture=True)
                self.assertEqual((len(rows), saves, launch.call_count), (48, 56, 8))
                raw.open.assert_called_once_with("x")
                self.assertEqual(json.loads(raw_stream.getvalue()), rows)
        self.text = stream.getvalue()
        self.raw = raw_stream.getvalue() or None
        return [json.loads(line) for line in stream.getvalue().splitlines()]

    def test_known_clock_and_complete_rotations(self):
        events = self.capture()
        result = journal.audit(saved(self.text, self.raw), MODES)
        self.assertEqual(result["scored"], 48)
        self.assertEqual(result["warmups"], {"success": 8})
        self.assertEqual(result["task_median_ms"], {"native": 10, "blood": 10})
        self.assertEqual(len(result["phases_ms"]["native"]), 10)
        for phases in result["phases_ms"].values():
            for value in phases.values():
                self.assertAlmostEqual(value, 1)
        self.assertEqual(events[29]["slot"], [1, 0, "blood", -1])
        # Two long confirmations shift nearest-rank p95, leaving the median alone.
        tail = events.copy()
        for i in (4, 6):
            row = tail[i]
            phases = dict(row["phases_ms"], confirmation=81)
            tail[i] = dict(row, task_ms=90, phases_ms=phases)
        rows = json.loads(self.raw)
        for row in rows[:2]:
            row["task_ms"] = 90
        slow = journal.summarize(tail, MODES, measurements=rows)
        self.assertAlmostEqual(slow["phases_ms"]["native"]["confirmation"], 1)
        self.assertEqual(slow["phases_p95_ms"]["native"]["confirmation"], 81)

        start, finish = events[3:5]
        for label, broken in {
            "missing visit": events[:3] + events[5:],
            "duplicate": events[:5] + events[3:],
            "lost finish": events[:4],
            "truncated": events[:-1],
            "extra after completion": events + [False],
            "different run": [dict(start, run="other"), finish],
            "wrong order": [dict(start, slot=[0, 1, "native", 0]), finish],
            "stale success": [start, dict(finish, **{"pass": False})],
            "wrong effect": [start, dict(finish, record_seen=False)],
            "bad total": [start, dict(finish, task_ms=1)],
            "missing phase": [start, dict(finish, phases_ms={})],
        }.items():
            if len(broken) == 2:
                broken = events[:3] + broken + events[5:]
            with self.subTest(label=label), self.assertRaises(ValueError):
                journal.summarize(broken, MODES, measurements=json.loads(self.raw))

    def test_lost_ack_late_write_does_not_earn_a_win(self):
        events = self.capture("late")
        result = journal.summarize(events, MODES)
        self.assertEqual(result["attempted"], 2)
        self.assertEqual(result["scored"], 0)
        self.assertNotIn("task_median_ms", result)
        self.assertEqual(
            result["measured_slots"], dict(success=1, indeterminate=1, skipped=46)
        )
        row = events[6]
        self.assertEqual(row["phase"], "save")
        self.assertEqual(row["posts_at_error"], ["received"])
        self.assertFalse(row["record_at_error"])
        self.assertTrue(row["record_seen"])
        self.assertEqual(row["posts"], ["received", "saved"])
        self.assertNotIn("confirmation", row["phases_ms"])

    def test_cancel_while_posting_confirming_or_closing(self):
        for fault in ("partial", "confirmation", "fixture_close", "engine_close"):
            with self.subTest(fault=fault):
                events = self.capture(fault)
                result = journal.audit(saved(self.text, self.raw), MODES)
                self.assertEqual(result["scored"], 0)
                self.assertFalse(result["complete"])
                self.assertEqual(events[-1]["event"], "aborted")
                if fault == "engine_close":
                    self.assertEqual(result["measured_slots"], {"success": 48})
                    continue
                row = events[6]
                self.assertEqual(row["error"], "KeyboardInterrupt")
                self.assertEqual(row["record_seen"], fault != "partial")
                self.assertEqual(row["posts_at_error"].count("received"), 1)
                if fault != "fixture_close":
                    self.assertEqual(row["status"], "indeterminate")
        self.capture("log_close")
        with self.assertRaisesRegex(ValueError, "Missing measurements"):
            journal.audit(saved(self.text, self.raw), MODES)

    def test_torn_writes_and_repeated_order_across_runs(self):
        first = self.capture()
        log, raw = self.text, self.raw
        second = self.capture()
        second_raw = self.raw
        self.assertNotEqual(first[0]["run"], second[0]["run"])
        self.assertEqual(first[3]["slot"], second[3]["slot"])
        lines = log.splitlines(keepends=True)
        prefix = "".join(lines[:4])
        partial = self.capture("late")
        self.assertTrue(partial[6]["record_seen"])
        rows = json.loads(raw)
        for label, text, measurements in (
            ("before plan", "", None),
            ("unresolved start", prefix, None),
            ("mid-finish", prefix + lines[4][:40], None),
            ("before last delimiter", log[:-1], raw),
            ("mid-measurements", log, raw[:-1]),
            ("missing journal", None, raw),
            ("other run", log, second_raw),
            ("aborted with other rows", self.text, raw),
        ):
            with self.subTest(label=label), self.assertRaises(ValueError):
                journal.audit(saved(text, measurements), MODES)
        with patch.object(measure, "visual") as visual, patch.object(
            measure.subprocess, "check_output"
        ) as compare:
            with self.assertRaises(ValueError):
                measure.score(rows, saved(self.text, raw), MODES)
            with self.assertRaises(ValueError):
                measure.score(json.loads(second_raw), saved(log, raw), MODES)
            visual.assert_not_called()
            compare.assert_not_called()
            visual.return_value = {"pass": True}
            pairs = [
                dict(name=r["file"], defaultPass=True) for r in rows if r["engine"] == "blood"
            ]
            compare.return_value = json.dumps({"pairs": pairs}).encode()
            with redirect_stdout(io.StringIO()):
                measure.score(rows, saved(log, raw), MODES)
            self.assertEqual(visual.call_count, 24)
            compare.assert_called_once()
            self.assertEqual(rows, json.loads(raw))

    def test_pre_dispatch_duplicate_write_attempt_and_launch_failure(self):
        for fault in ("pre", "duplicate", "launch"):
            with self.subTest(fault=fault):
                events = self.capture(fault)
                result = journal.summarize(events, MODES)
                self.assertFalse(result["complete"])
                self.assertEqual(result["scored"], 0)
                if fault == "launch":
                    self.assertEqual(result["measured_slots"], {"skipped": 48})
                    self.assertEqual(result["warmups"], {"skipped": 8})
                else:
                    self.assertEqual(events[6]["status"], "failed")
                    self.assertEqual(events[6]["record_seen"], fault == "duplicate")
                    expected = 0 if fault == "pre" else 2
                    self.assertEqual(events[6]["posts"].count("received"), expected)

    def test_legacy_totals_have_no_phase_or_attempt_evidence(self):
        for name, modes in (("native", MODES), ("checkout", measure.MODES)):
            path = Path(__file__).resolve().parents[1] / "evidence" / name
            result = journal.audit(path, modes)
            original = json.loads((path / "scored.json").read_text())["summary"]
            self.assertEqual(result["measured"], 24 * len(modes))
            self.assertEqual(
                result["task_median_ms"], {m: original[m]["median_ms"] for m in modes}
            )
            self.assertIsNone(result["phases_ms"])
            self.assertIsNone(result["attempted"])

    def test_default_collector_keeps_the_original_rows_without_a_journal(self):
        directory = MagicMock()
        result = {"steps": journal.STEPS, "task_ms": 4}
        with (
            patch.object(measure, "launch", return_value=nullcontext(object())),
            patch.object(measure, "example", return_value=nullcontext(({}, {}))),
            patch.object(measure, "execute", return_value=(result, {})) as execute,
            patch.object(journal, "record") as recorder,
            redirect_stdout(io.StringIO()),
        ):
            rows = measure.collect(directory, MODES)
        recorder.assert_not_called()
        self.assertEqual(execute.call_count, 56)
        self.assertEqual(len(rows), 48)
        self.assertEqual(rows[12]["file"], "1-0-blood-6.png")
        self.assertEqual(
            set(rows[0]), {"round", "visit", "engine", "launch_ms", "file", "steps", "task_ms"}
        )
