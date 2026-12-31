"""Exercise the runner and real CDP transport logic against a scripted wire."""

import io
import json
import unittest
from collections import deque
from contextlib import contextmanager, nullcontext, redirect_stdout
from importlib.util import find_spec
from unittest.mock import MagicMock, patch
from urllib.parse import urldefrag

from agent_browser import run
from agent_browser.engines import CDP, SIZE, MouseDispatchError

URL = "http://127.0.0.1/record/1"
OTHER = "http://127.0.0.1/record/2"
GESTURE = ["mouseMoved", "mousePressed", "mouseReleased"]


def event(method, session="S", **params):
    return dict(sessionId=session, method=method, params=params)


def commit(loader="A", url=URL, frame="M", session="S"):
    doc = dict(id=frame, loaderId=loader, url=url)
    if frame != "M":
        doc["parentId"] = "M"
    return event("Page.frameNavigated", session, frame=doc)


def load(loader="A", frame="M"):
    return event("Page.lifecycleEvent", name="load", frameId=frame, loaderId=loader)


def redirect(source, target, loader="A"):
    return event(
        "Network.requestWillBeSent",
        frameId="M",
        loaderId=loader,
        type="Document",
        redirectResponse=dict(url=source, status=302),
        request=dict(url=target),
    )


class Wire:
    """Each document has the same form. A successful save belongs to its loader."""

    def __init__(self, events, *, early=False, same=False, replace_at=None):
        self.events = events
        self.early = early
        self.same = same
        self.replace_at = replace_at
        self.next_loader = "A"
        self.root = dict(
            id="M", loaderId="A" if same else "blank", url=URL if same else "about:blank"
        )
        self.queue = deque()
        self.commands = []
        self.dispatched = []
        self.points = []
        self.writes = []

    def send(self, wire):
        msg = json.loads(wire)
        op, params = msg["method"], msg["params"]
        self.commands.append(op)
        reply = dict(id=msg["id"], result={})
        if "sessionId" in msg:
            reply["sessionId"] = msg["sessionId"]
        if op == "Target.getTargets":
            reply["result"] = dict(targetInfos=[dict(targetId="T", type="page")])
        elif op == "Target.attachToTarget":
            reply["result"] = dict(sessionId="S")
        elif op == "Page.getFrameTree":
            reply["result"] = dict(frameTree=dict(frame=self.root))
        elif op == "Page.navigate":
            reply["result"] = dict(frameId="M")
            if not self.same:
                reply["result"]["loaderId"] = self.next_loader
            if self.early:
                self.queue.extend(self.events)
            self.queue.append(reply)
            if not self.early:
                self.queue.extend(self.events)
            return
        elif op == "Runtime.evaluate":
            expr = params["expression"]
            if expr == "[innerWidth,innerHeight]":
                value = list(SIZE)
            elif expr == run.INSPECT + '("#save")':
                value = dict(count=1, ready=True, visible=True, point=[40, 30])
                if self.replace_at == "lookup":
                    # No notification. Only a fresh root lookup can catch this.
                    self.root = dict(id="M", loaderId="B", url=URL)
            elif expr == run.INSPECT + '("#status")':
                saved = self.root["loaderId"] in self.writes
                value = dict(count=1, visible=True, text="Saved" if saved else "Empty")
            else:
                raise AssertionError("Unexpected script")
            reply["result"] = dict(result=dict(value=value))
        elif op == "Input.dispatchMouseEvent":
            phase = params["type"]
            self.dispatched.append((phase, self.root["loaderId"]))
            self.points.append((params["x"], params["y"]))
            self.mouse(phase, reply)
            return
        elif op not in (
            "Page.enable",
            "Page.setLifecycleEventsEnabled",
            "Network.enable",
            "Emulation.setDeviceMetricsOverride",
        ):
            raise AssertionError(op)
        self.queue.append(reply)

    def mouse(self, phase, reply):
        if phase == "mouseReleased":
            self.writes.append(self.root["loaderId"])
        if self.replace_at == phase:
            self.queue.append(commit("B"))
        if self.replace_at == "silent-" + phase:
            self.root = dict(id="M", loaderId="B", url=URL)
        self.queue.append(reply)

    def recv(self, timeout):
        if not self.queue:
            raise TimeoutError("No more events")
        msg = self.queue.popleft()
        if msg.get("sessionId") == "S":
            if msg.get("method") == "Page.frameNavigated":
                frame = msg["params"]["frame"]
                if frame["id"] == "M":
                    self.root = frame
            elif msg.get("method") == "Page.navigatedWithinDocument":
                url, fragment = urldefrag(msg["params"]["url"])
                self.root = dict(self.root, url=url, urlFragment="#" + fragment)
        return json.dumps(msg)


class DeliveryWire(Wire):
    """The controller cannot see whether an unacknowledged command was accepted."""

    def __init__(self, phase, fault):
        super().__init__([commit(), load()])
        self.phase = phase
        self.fault = fault
        self.accepted = []
        self.deferred = []
        self.late_replies = []

    def mouse(self, phase, reply):
        sent = self.dispatched[-1]
        if sent[1] == "C":
            # A stale acknowledgment competes with the next deliberate press.
            if phase == "mousePressed":
                self.queue.extend(self.late_replies)
                self.late_replies.clear()
            self.accepted.append(sent)
            return super().mouse(phase, reply)
        if phase != self.phase:
            self.accepted.append(sent)
            self.prior = reply
            self.queue.append(reply)
            return

        if self.fault != "dropped":
            self.accepted.append(sent)
            if phase != "mouseMoved":
                ledger = self.deferred if self.fault == "lost" else self.writes
                ledger.append(sent[1])
        if self.fault in ("lost", "dropped"):
            # Only a duplicate of the *previous* phase's reply arrives.
            self.queue.append(self.prior)
        elif self.fault == "late":
            self.queue.append(commit("B"))
            self.late_replies.append(reply)
        elif self.fault == "reply first":
            self.queue.extend([reply, commit("B")])
        elif self.fault == "silent":
            self.root = dict(id="M", loaderId="B", url=URL)
            self.queue.append(reply)
        else:
            raise AssertionError(self.fault)

    def settle(self):
        self.writes.extend(self.deferred)
        self.deferred.clear()


class NavigationTests(unittest.TestCase):
    def trial(self, wire, *, success=False, phases=(), url=URL):
        plan = dict(
            url=url,
            steps=[
                {"expect": "#status", "text": "Empty"},
                {"click": "#save"},
                {"expect": "#status", "text": "Saved"},
            ],
        )
        out = MagicMock()
        with (
            patch.object(run, "launch", return_value=nullcontext(CDP(wire))),
            redirect_stdout(io.StringIO()),
        ):
            ok = run.compare(["chromium"], plan, out, 0, 0)
        report = json.loads((out / "results.json").write_text.call_args.args[0])
        row = report["results"]["chromium"]
        self.assertEqual(ok, success, row)
        self.assertEqual(row["pass"], success)
        if success:
            self.assertEqual(row["steps"][-1]["text"], "Saved")
        elif wire.replace_at:
            outcome = "indeterminate" if "mousePressed" in phases else "before_press"
            self.assertTrue(row["error"].startswith("MouseDispatchError " + outcome), row)
        else:
            self.assertIn(row["error"].split()[0], ("RuntimeError", "TimeoutError"))
        self.assertEqual(wire.commands.count("Page.navigate"), 1)
        self.assertIn("Page.setLifecycleEventsEnabled", wire.commands)
        self.assertIn("Network.enable", wire.commands)
        expected = GESTURE if success else phases
        self.assertEqual(wire.dispatched, [(phase, "A") for phase in expected])
        self.assertEqual(wire.writes, ["A"] if "mouseReleased" in expected else [])

    def test_original_sixteen(self):
        # Same eight sequences and two response orders as the original repro.
        # The enabled lifecycle domain now also identifies the loader that fired.
        scenarios = {
            "valid": ([commit()], "A", True),
            "iframe": ([commit(), commit("child", frame="child")], "A", True),
            "other session": ([commit(), commit("B", session="S2")], "A", True),
            "wrong URL only": ([commit("B", OTHER)], "B", False),
            "wrong frame only": ([commit("B", frame="child")], "B", False),
            "replace": ([commit(), commit("B", OTHER)], "B", False),
            "reload": ([commit(), commit("B")], "B", False),
            "different loader only": ([commit("B")], "B", False),
        }
        for name, (commits, loader, success) in scenarios.items():
            for early in (True, False):
                with self.subTest(case=name, early=early):
                    events = commits + [event("Page.loadEventFired"), load(loader)]
                    self.trial(Wire(events, early=early), success=success)

    def test_load_must_belong_to_this_frame_and_loader(self):
        for signal in (event("Page.loadEventFired"), load("old"), load(frame="child")):
            with self.subTest(signal=signal):
                self.trial(Wire([commit(), signal]))

    def test_only_proven_local_redirects(self):
        other_origin = "http://127.0.0.1:9001/"
        for name, events, success in (
            ("redirect", [redirect(URL, OTHER), commit(url=OTHER)], True),
            ("unexplained", [commit(url=OTHER)], False),
            ("foreign loader", [redirect(URL, OTHER, "B"), commit(url=OTHER)], False),
            ("wrong origin", [redirect(URL, other_origin), commit(url=other_origin)], False),
        ):
            with self.subTest(case=name):
                self.trial(Wire(events + [load()], early=True), success=success)

    def test_same_document(self):
        url = URL + "#details"
        within = event("Page.navigatedWithinDocument", frameId="M", url=url)
        self.trial(Wire([within], same=True, early=True), url=url, success=True)
        self.trial(Wire([within], same=True), url=URL + "#wrong")
        self.trial(Wire([commit("B"), within], same=True), url=url)

    def test_replaced_after_load(self):
        self.trial(Wire([commit(), load(), commit("B")], early=True))
        self.trial(Wire([commit(), load(), event("Page.frameDetached", frameId="M")]))

    def test_replaced_after_lookup_without_event(self):
        self.trial(Wire([commit(), load()], replace_at="lookup"))

    @unittest.skipUnless(find_spec("playwright"), "optional assignment dependencies")
    def test_assignment_raw_input_uses_same_guard(self):
        from benchmarks.assignment.compare import SimpleCDP

        wire = Wire([commit(), load()])
        adapter = SimpleCDP(wire)
        adapter.attach()
        adapter.navigate(URL)
        wire.root["loaderId"] = "B"
        with self.assertRaisesRegex(RuntimeError, "Document changed"):
            adapter.command("Input.dispatchMouseEvent", type="mouseMoved", x=40, y=30)
        self.assertEqual(wire.dispatched, [])

    def test_no_continuation_or_retry_after_replacement(self):
        for i, phase in enumerate(GESTURE, 1):
            with self.subTest(phase=phase):
                self.trial(Wire([commit(), load()], replace_at=phase), phases=GESTURE[:i])
        for i, phase in enumerate(GESTURE[:-1], 1):
            with self.subTest(silent=phase):
                wire = Wire([commit(), load()], replace_at="silent-" + phase)
                self.trial(wire, phases=GESTURE[:i])

    def delivery_cases(self, adapter):
        # Phase, disruption, number accepted, commits at failure, after settling.
        for phase, fault, accepted, immediate, final in (
            ("mouseMoved", "silent", 1, 0, 0),
            ("mousePressed", "silent", 2, 1, 1),
            ("mousePressed", "late", 2, 1, 1),
            ("mousePressed", "lost", 2, 0, 1),
            ("mousePressed", "dropped", 1, 0, 0),
            ("mouseReleased", "late", 3, 1, 1),
            ("mouseReleased", "lost", 3, 0, 1),
            ("mouseReleased", "dropped", 2, 0, 0),
            ("mouseReleased", "reply first", 3, 1, 1),
            ("mouseReleased", "silent", 3, 1, 1),
        ):
            with self.subTest(phase=phase, fault=fault):
                wire = DeliveryWire(phase, fault)
                client = adapter(wire)
                if adapter is CDP:
                    navigate = client.goto
                else:
                    client.attach()
                    navigate = client.navigate
                navigate(URL)
                with self.assertRaises(MouseDispatchError) as error:
                    client.click("#save", (40, 30))
                outcome = "before_press" if phase == "mouseMoved" else "indeterminate"
                self.assertEqual(error.exception.outcome, outcome)
                if fault in ("lost", "dropped"):
                    self.assertIsInstance(error.exception.__cause__, TimeoutError)
                self.assertIsNone(client.document)
                with self.assertRaisesRegex(MouseDispatchError, "No verified document"):
                    client.command("Input.dispatchMouseEvent", type="mouseMoved", x=140, y=30)
                sent = [(p, "A") for p in GESTURE[: GESTURE.index(phase) + 1]]
                self.assertEqual(wire.dispatched, sent)
                self.assertEqual(wire.accepted, sent[:accepted])
                self.assertEqual(wire.writes, ["A"] * immediate)
                wire.settle()
                self.assertEqual(wire.writes, ["A"] * final)

                # Only after independent reconciliation, choose a different record.
                wire.next_loader = "C"
                wire.events = [commit("C", OTHER), load("C")]
                navigate(OTHER)
                client.click("#other", (140, 30))
                wire.settle()
                new = [(p, "C") for p in GESTURE]
                self.assertEqual(wire.dispatched, sent + new)
                self.assertEqual(wire.points, [(40, 30)] * len(sent) + [(140, 30)] * 3)
                self.assertEqual(wire.accepted, sent[:accepted] + new)
                self.assertEqual(wire.writes, ["A"] * final + ["C"])
                self.assertEqual(wire.commands.count("Page.navigate"), 2)
                self.assertFalse(wire.queue or wire.late_replies)

    def test_runner_partial_delivery(self):
        self.delivery_cases(CDP)

    @unittest.skipUnless(find_spec("playwright"), "optional assignment dependencies")
    def test_assignment_partial_delivery(self):
        from benchmarks.assignment.compare import SimpleCDP

        self.delivery_cases(SimpleCDP)


class ComparisonReplayTests(unittest.TestCase):
    def compare_slots(self, middle, *, custom=True, cleanup_error=False):
        # Engine names select slots only. All input and storage stay in memory.
        names = ["chromium", "blood", "native"]
        wires = [Wire([commit(), load()]), middle, Wire([commit(), load()])]
        if custom:
            for wire in wires[1:]:
                wire.writes = wires[0].writes
        plan = dict(
            url=URL,
            steps=[{"click": "#save"}, {"expect": "#status", "text": "Saved"}],
        )

        @contextmanager
        def launch(name):
            try:
                yield CDP(wires[names.index(name)])
            finally:
                if name == "blood" and cleanup_error:
                    raise OSError("mock close failure")

        out = MagicMock()
        with (
            patch.object(run, "launch", side_effect=launch) as started,
            patch.object(run, "example", side_effect=lambda: nullcontext((plan, None))),
            redirect_stdout(io.StringIO()),
        ):
            ok = run.compare(names, plan if custom else None, out, 0, 0, replay=custom)
        report = json.loads((out / "results.json").write_text.call_args.args[0])
        rows = report["results"]
        self.assertEqual(list(rows), names)
        self.assertTrue(rows["chromium"]["pass"])
        self.assertEqual(ok, all(r["pass"] for r in rows.values()))
        return rows, wires, started.call_count

    def test_custom_plan_stops_after_indeterminate_click(self):
        for phase, fault, cleanup in (
            ("mousePressed", "late", False),
            ("mouseReleased", "lost", False),
            ("mouseReleased", "lost", True),
            ("mouseReleased", "dropped", False),
        ):
            with self.subTest(phase=phase, fault=fault, cleanup=cleanup):
                middle = DeliveryWire(phase, fault)
                rows, wires, launches = self.compare_slots(middle, cleanup_error=cleanup)
                self.assertEqual(launches, 2)
                self.assertEqual(wires[2].commands, [])
                self.assertFalse(rows["blood"]["pass"])
                self.assertIn("MouseDispatchError indeterminate", rows["blood"]["error"])
                self.assertEqual("mock close failure" in rows["blood"]["error"], cleanup)
                self.assertEqual(
                    rows["native"],
                    {
                        "pass": False,
                        "error": "Skipped after an indeterminate click in blood",
                    },
                )
                middle.settle()
                self.assertEqual(len(wires[0].writes), 1 if fault == "dropped" else 2)

    def test_independent_or_known_safe_comparisons_continue(self):
        for custom, middle in (
            (False, DeliveryWire("mouseReleased", "lost")),
            (True, DeliveryWire("mouseMoved", "silent")),
            (True, Wire([commit(), load()])),
        ):
            with self.subTest(custom=custom, fault=getattr(middle, "fault", None)):
                rows, wires, launches = self.compare_slots(middle, custom=custom)
                self.assertEqual(launches, 3)
                self.assertEqual(
                    rows["blood"]["pass"], not isinstance(middle, DeliveryWire)
                )
                self.assertTrue(rows["native"]["pass"])
                self.assertEqual(wires[2].dispatched, [(p, "A") for p in GESTURE])


class ReportingTests(unittest.TestCase):
    def test_cli_shows_each_outcome_and_fails_closed(self):
        from agent_browser import __main__ as cli

        plan, out = MagicMock(), MagicMock()
        steps = [{"click": "#save"}, {"expect": "#status", "text": "Saved"}]
        plan.read_text.return_value = json.dumps(dict(url=URL, steps=steps))
        out.exists.return_value = False
        args = ["lab", "plan", "--engines", "chromium,blood,native", "--allow-replay"]
        args.extend(["--out", "memory"])
        wires = [Wire([commit(), load()]), DeliveryWire("mouseReleased", "lost")]
        console = io.StringIO()
        with (
            patch("sys.argv", args),
            patch.object(cli, "Path", side_effect=lambda n: plan if n == "plan" else out),
            patch.object(
                run, "launch", side_effect=[nullcontext(CDP(w)) for w in wires]
            ) as start,
            redirect_stdout(console),
        ):
            self.assertEqual(cli.main(), 1)
        self.assertEqual(start.call_count, 2)
        lines = [line.split()[:2] for line in console.getvalue().splitlines()[1:]]
        self.assertEqual(
            lines,
            [["chromium", "PASS"], ["blood", "INDETERMINATE"], ["native", "SKIPPED"]],
        )
        rows = json.loads((out / "results.json").write_text.call_args.args[0])["results"]
        self.assertIn("task_ms", rows["chromium"])
        for name in ("blood", "native"):
            self.assertEqual(set(rows[name]), {"pass", "error"})
            self.assertFalse(rows[name]["pass"])

    def test_scoring_rejects_stale_evidence_before_writing(self):
        from benchmarks.checkout import measure

        rows = [
            dict(
                round=i // 6,
                visit=i % 6,
                engine="sample",
                launch_ms=4,
                task_ms=12,
                file="unused.png",
                steps=[{"text": "Saved River Bend"}],
            )
            for i in range(24)
        ]
        out = MagicMock()
        (out / "images.json").exists.return_value = False
        with (
            patch.object(
                measure.subprocess, "check_output", return_value=b'{"pairs":[]}'
            ) as match,
            redirect_stdout(io.StringIO()),
        ):
            for error in (
                "MouseDispatchError indeterminate",
                "Skipped after an indeterminate click",
            ):
                stale = {**rows[-1], "pass": False, "error": error}
                with self.assertRaisesRegex(ValueError, "Cannot score"):
                    measure.score(rows[:-1] + [stale], out, modes=["sample"])
            match.assert_not_called()
            saved = (out / "scored.json").write_text
            saved.assert_not_called()
            measure.score(rows, out, modes=["sample"])
        saved.assert_called_once()
        self.assertEqual(json.loads(saved.call_args.args[0])["summary"]["sample"]["n"], 24)
