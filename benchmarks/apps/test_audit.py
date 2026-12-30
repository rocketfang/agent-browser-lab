"""Adversarial evidence tests. No browser and no network."""
from collections import Counter
from copy import deepcopy
import gzip
import itertools
import unittest

from audit import all_rows, assess, fault_detected, good_pairs, read, verify, verify_build
from checks import overhead, panels, scroll
from cases import APPS, DRIVERS, FAULTS
from inputs import HERE, sha
from machines import strict_json
from matrix import ORDERS, visits


class AuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = read(HERE / "macos.json.gz")
        cls.example = next(r for s in cls.report["runs"] for r in s["visits"] if assess(r) == "pass")

    def test_matched(self):
        self.assertEqual(len(ORDERS), 6)
        self.assertEqual(set(ORDERS), set(itertools.permutations(DRIVERS)))
        observed = Counter(v for block in range(6) for v in visits(block))
        self.assertEqual(observed, Counter(itertools.product(APPS, range(1, 13), (0, 40))))

    def test_false_receipt(self):
        for key, replacement in (("writes", []), ("submitted", []), ("leaked", True), ("reads", 2)):
            row = deepcopy(self.example)
            row["ledger"][key] = replacement
            self.assertNotEqual(assess(row), "pass")
        row = deepcopy(self.example)
        row["ledger"]["writes"].append(row["ledger"]["writes"][0])
        self.assertEqual(assess(row), "multiple writes")
        row["ledger"]["writes"] = [{"id": "Other"}]
        self.assertEqual(assess(row), "wrong write")

    def test_visual_does_not_prove_commit(self):
        row = deepcopy(self.example)
        row["act"]["texts"][0] = "Incorrect visible result"
        self.assertEqual(assess(row), "final UI")
        row = deepcopy(self.example)
        row["assets"] = []
        self.assertEqual(assess(row), "resources")

    def test_faults(self):
        for session in self.report["diagnostics"]:
            self.assertEqual([r["fault"] for r in session["probes"]], list(FAULTS))
            for row in session["probes"]:
                self.assertTrue(fault_detected(row))
                tampered = deepcopy(row)
                tampered["ledger"]["submitted"] *= 2
                self.assertFalse(fault_detected(tampered))

    def test_drop_or_duplicate(self):
        for mutate in ("drop", "replay", "short", "wrong-order", "missing-browser", "changed-pixel"):
            report = deepcopy(self.report)
            run = report["runs"][0]
            if mutate == "drop":
                run["visits"].pop()
            elif mutate == "replay":
                run["visits"][0]["case"] = run["warm"]["case"]
            elif mutate == "short":
                run["warm"]["act"]["completed"] -= 1
            elif mutate == "wrong-order":
                report["runs"].reverse()
            elif mutate == "missing-browser":
                report["runs"][1]["warm"]["memory"] = [dict(kind="node", physical=2, resident=3)]
            else:
                report["diagnostics"][0]["views"][0]["pngSHA"] = "0" * 64
            with self.assertRaises(ValueError, msg=mutate):
                verify(report)

    def test_failure_cannot_win(self):
        report = deepcopy(self.report)
        pairs = good_pairs(report)
        self.assertTrue(pairs)
        row = pairs[0]["flesh"]
        row["totalMs"] = 0.01
        row["ledger"]["writes"] = []
        self.assertEqual(len(good_pairs(report)), len(pairs) - 1)

    def test_all_misses_precede_submission(self):
        failures = [r for r in all_rows(self.report) if assess(r) != "pass"]
        self.assertEqual(len(failures), 24)
        for row in failures:
            self.assertEqual((row["driver"], row["app"], row["act"]["completed"]), ("flesh", "stock", 2))
            self.assertEqual(row["ledger"]["submitted"], [])
            self.assertEqual(row["ledger"]["writes"], [])

    def test_screenshot_evidence(self):
        for session in self.report["diagnostics"][:2]:
            row = next(r for r in session["views"] if r["app"] == "stock")
            self.assertEqual(row["open"]["texts"][1], "S1395")
            path = HERE / "evidence" / ("inventory-" + row["driver"] + ".png")
            self.assertEqual(sha(path.read_bytes()), row["pngSHA"])

    def test_pairwise_speed_is_not_a_coverage_score(self):
        for lag in (0, 40):
            pairs = good_pairs(self.report, lag=lag)
            self.assertEqual(len(pairs), 48)
            for d in ("playwright", "cdp"):
                self.assertEqual(sum(p["flesh"]["totalMs"] < p[d]["totalMs"] for p in pairs), 48)
        totals = {d: sum(r["totalMs"] for r in all_rows(self.report) if r["driver"] == d) for d in DRIVERS}
        self.assertGreater(totals["flesh"], totals["playwright"])

    def test_routing_costs_are_counted(self):
        from checks import routing

        study = strict_json(gzip.decompress((HERE / "macos-routing.json.gz").read_bytes()))
        routing.verify(study, self.report)
        for trial in study["trials"]:
            parts = trial["segments"]
            self.assertEqual(len(parts), {"playwright": 1, "cdp": 1, "in-order": 5, "grouped": 2}[trial["policy"]])
            jobs = [r for part in parts for r in part["rows"]]
            self.assertEqual(Counter((r["app"], r["lag"]) for r in jobs),
                             Counter(itertools.product(APPS, (0, 40))))
            self.assertFalse(any(r["driver"] == "flesh" and r["app"] == "stock" for r in jobs))
        first = study["trials"][0]
        first["wallMs"] = sum(r["totalMs"] for part in first["segments"] for r in part["rows"])
        with self.assertRaises(ValueError):
            routing.verify(study, self.report)


class ScrollRecordingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old = read(HERE / "macos.json.gz")
        cls.new = read(HERE / "macos-nested-session.json.gz")
        cls.panels = strict_json(gzip.decompress((HERE / "macos-nested-panels.json.gz").read_bytes()))

    def test_independent_complete_sessions(self):
        scroll.verify_comparison(self.old, self.new)
        self.assertEqual(len(good_pairs(self.new)), 120)
        self.assertEqual(len(good_pairs(self.new, app="stock")), 24)
        panels.verify(self.panels, self.new)

    def test_ledger_and_screenshot_show_same_inventory_task(self):
        for session, filename in zip(self.new["diagnostics"][:2],
                                     ("inventory-flesh-nested.png", "inventory-playwright.png"), strict=True):
            row = next(r for r in session["views"] if r["app"] == "stock")
            self.assertEqual(sha((HERE / "evidence" / filename).read_bytes()), row["pngSHA"])
            self.assertEqual(row["ledger"]["writes"], [dict(id="S1395", bin="R6-10", previous=15, units=28)])
            self.assertEqual(assess(row), "pass")

    def test_recovery_notes_match_the_two_recordings(self):
        info = strict_json((HERE / "evidence/nested-build.json").read_bytes())
        for key, session in (("prior", self.old), ("build", self.new)):
            self.assertEqual(info[key]["source"], session["environment"]["source"])
            self.assertEqual(info[key]["sha256"], session["environment"]["fleshSHA"])
        recovery = info["continuation"]
        self.assertEqual(recovery["matchedOriginals"], recovery["originalObjects"])
        self.assertEqual(recovery["originalObjects"] + recovery["remainingObjects"], recovery["llvmUnits"])
        for name, digest in info["reversePatches"].items():
            self.assertEqual(sha((HERE / "evidence" / name).read_bytes()), digest)

    def test_partial_cases_excluded_and_never_reused(self):
        seen = scroll.case_ids(self.old) | scroll.case_ids(self.new)
        for suffix, size in (("", 67), ("-2", 171)):
            partial = HERE / f"macos-nested-partial{suffix}.json.gz"
            self.assertEqual(scroll.inspect_interrupted(partial, self.new, seen), size)
        self.assertTrue(seen.isdisjoint(r["case"] for r in self.panels["rows"]))
        seen.update(r["case"] for r in self.panels["rows"])
        extra = strict_json(gzip.decompress((HERE / "macos-nested-overhead.json.gz").read_bytes()))
        self.assertEqual(len(overhead.verify(extra, self.new)), 96)
        jobs = [row for launch in extra["runs"] for row in [launch["warm"], *launch["visits"]]]
        self.assertTrue(seen.isdisjoint(row["case"] for row in jobs))
        extra["runs"][0]["sha"] = extra["runs"][1]["sha"]
        with self.assertRaises(ValueError):
            overhead.verify(extra, self.new)

    def test_build_identity_is_a_tuple(self):
        for a, b in ((self.old, self.new), (self.new, self.old)):
            for key in ("source", "fleshSHA", "inputs"):
                env = dict(a["environment"])
                env[key] = b["environment"][key]
                with self.assertRaises(ValueError, msg=key):
                    verify_build(env)
            env = deepcopy(a["environment"])
            env["inputs"]["benchmarks/apps/run.py"] = "0" * 64
            with self.assertRaises(ValueError):
                verify_build(env)

    def test_comparison_rejects_reuse_and_mismatched_runtimes(self):
        for kind in ("reused-ledger", "react", "node", "fault"):
            changed = deepcopy(self.new)
            if kind == "reused-ledger":
                changed["runs"][0]["warm"]["case"] = self.old["diagnostics"][0]["views"][0]["case"]
            elif kind == "react":
                changed["assets"]["react.js"] = "0" * 64
            elif kind == "node":
                changed["environment"]["nodeSHA"] = "0" * 64
            else:
                changed["diagnostics"][0]["probes"][0]["ledger"]["submitted"] = []
            with self.assertRaises(ValueError, msg=kind):
                scroll.verify_comparison(self.old, changed)

    def test_stock_commit_and_motion_are_both_required(self):
        for kind in ("assisted", "wrong-panel", "miss", "different-sku", "duplicate", "short"):
            data = deepcopy(self.panels)
            row = data["rows"][0]
            self.assertEqual(row["variant"], "nested")
            if kind == "assisted":
                row["bounds"][1] = row["hit"][1]
            elif kind == "wrong-panel":
                row["hit"][1][3:5] = [0, 500]
            elif kind == "miss":
                row["hit"][1][-1] = False
            elif kind == "different-sku":
                row["hit"][0] = "edit-S0"
            elif kind == "duplicate":
                row["ledger"]["writes"] *= 2
            else:
                data["rows"].pop()
            with self.assertRaises(ValueError, msg=kind):
                panels.verify(data, self.new)


if __name__ == "__main__":
    unittest.main()
