import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from agent_browser.engines import SIZE
from agent_browser.run import compare, execute, locate, validate, visual

URL = "http://127.0.0.1:9000/"
END = {"expect": "#status", "text": "Saved"}
PLAN = {"url": URL, "steps": [END, {"screenshot": True}]}


def png(change=False, size=SIZE):
    out = io.BytesIO()
    image = Image.new("RGB", size, "white")
    if change:
        image.putpixel((5, 9), (235, 255, 250))
    image.save(out, "PNG")
    return out.getvalue()


class TestChecks(unittest.TestCase):
    def test_no_missing_or_stale_confirmation(self):
        for steps in [
            [],
            [{"click": "#save"}],
            [END, {"click": "#save"}],
            [{"screenshot": True}],
            [END, {"screenshot": False}],
        ]:
            with self.assertRaises(ValueError):
                validate({"url": URL, "steps": steps})

    def test_no_accidental_replay(self):
        with tempfile.TemporaryDirectory() as d:
            plan = dict(PLAN, steps=[{"click": "#save"}, END])
            with self.assertRaisesRegex(ValueError, "disposable"):
                compare(["chromium", "blood"], plan, Path(d) / "out", 0, 0)

    def test_local_only(self):
        validate(PLAN)
        for url in [
            "file:///secret",
            "https://example.org",
            "http://localhost.example.org",
            "http://user@localhost/",
        ]:
            with self.assertRaises(ValueError):
                validate(dict(PLAN, url=url))

    def test_ambiguous_target_rejected(self):
        browser = Mock()
        browser.evaluate.return_value = {"count": 2}
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            locate(browser, "button", timeout=0)

    def test_covered_target_rejected(self):
        browser = Mock()
        browser.evaluate.return_value = {"count": 1, "ready": False, "point": [10, 20]}
        with self.assertRaises(TimeoutError):
            locate(browser, "button", timeout=0)

    def test_waits_for_observed_text(self):
        browser = Mock()
        browser.evaluate.side_effect = [
            {"count": 0},
            {"count": 1, "visible": True, "text": "Saved"},
        ]
        self.assertEqual(locate(browser, "#out", "Saved"), "Saved")

    def test_visible_label_cannot_prove_server_save(self):
        browser = Mock()
        browser.evaluate.side_effect = [
            list(SIZE),
            {"count": 1, "visible": True, "text": "Saved"},
        ]
        with self.assertRaisesRegex(RuntimeError, "Server record"):
            execute(browser, {"url": URL, "steps": [END]}, None, "fake", {})

    def test_pixel_delta_and_count(self):
        a, b = png(), png(True)
        self.assertFalse(visual(a, b, 19, 0)["pass"])
        self.assertTrue(visual(a, b, 20, 0)["pass"])
        self.assertTrue(visual(a, b, 0, 1 / (960 * 600))["pass"])
        self.assertEqual(visual(a, b, 0, 0)["pixels"], 1)

    def test_wrong_sized_png_rejected(self):
        with self.assertRaises(ValueError):
            visual(png(), png(size=(2, 2)), 0, 0)

    def test_missing_engine_fails_suite(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("agent_browser.run.launch", side_effect=FileNotFoundError),
        ):
            out = Path(tmp) / "run"
            self.assertFalse(compare(["blood"], PLAN, out, 0, 0))
            self.assertIn("FileNotFoundError", (out / "results.json").read_text())

    def test_changed_image_fails_suite(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("agent_browser.run.launch"),
            patch("agent_browser.run.execute") as exe,
        ):
            exe.side_effect = [({}, {"2": png()}), ({}, {"2": png(True)})]
            self.assertFalse(
                compare(["chromium", "blood"], PLAN, Path(tmp) / "r", 0, 0)
            )

    def test_rattle_spec_vectors(self):
        import csv

        with Path("experiments/rattle/read-cases.csv").open() as src:
            rows = list(csv.reader(src))[1:]
        self.assertEqual(len(rows), 12)
        for row in rows:
            n, a, b, v, w, result = map(int, row)
            self.assertEqual(int(n == 1 and a == b and v == w), result)


@unittest.skipUnless(os.environ.get("LAB_E2E"), "Enable with LAB_E2E=1")
class TestLive(unittest.TestCase):
    def test_end_to_end(self):
        engines = os.environ.get("LAB_ENGINES", "chromium,blood").split(",")
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "verified"
            ok = compare(engines, None, out, 0, 0)
            observed = json.loads((out / "results.json").read_text())["results"]
            for engine, result in observed.items():
                self.assertNotIn("error", result, engine)
                self.assertEqual(result["steps"][-1]["text"], "Saved River Bend")
                self.assertTrue((out / f"{engine}-6.png").is_file())
            self.assertEqual(ok, all(r["pass"] for r in observed.values()))
            if engines[0] == "chromium" and "playwright" in engines:
                self.assertTrue(observed["playwright"]["pass"])
