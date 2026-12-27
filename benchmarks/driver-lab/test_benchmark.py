"""Offline checks of the independent validator. Browsers are unnecessary here."""

import contextlib
import io
import unittest

import benchmark


def session(mode="cpp", task="spa"):
    return dict(
        engine="blood",
        mode=mode,
        work=task,
        round=1,
        cold_ms=42,
        results=[dict(ms=1, values=benchmark.request(task, 1, i)[1]) for i in range(3)],
    )


class Checks(unittest.TestCase):
    def test_stale_revision(self):
        row = session()
        row["results"][2]["values"] = row["results"][1]["values"]
        with self.assertRaisesRegex(ValueError, "Bad answer"):
            benchmark.validate(row)

    def test_missing_null(self):
        row = session(task="dense")
        row["results"][0]["values"].remove(None)
        with self.assertRaisesRegex(ValueError, "Bad answer"):
            benchmark.validate(row)

    def test_nan(self):
        row = session()
        row["cold_ms"] = float("nan")
        with self.assertRaisesRegex(ValueError, "Invalid timing"):
            benchmark.validate(row)

    def test_schedule(self):
        data = [session(d, t) for d in benchmark.DRIVERS for t in benchmark.TASKS]
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            benchmark.summarize(data[:-1])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            benchmark.summarize(data + data[:1])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            benchmark.summarize(data)
        self.assertEqual(len(out.getvalue().splitlines()), 10)


if __name__ == "__main__":
    unittest.main()
