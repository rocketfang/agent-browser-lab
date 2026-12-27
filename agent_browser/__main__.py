import argparse
import json
import time
from pathlib import Path

from .run import compare, validate


def main():
    parser = argparse.ArgumentParser(
        description="Run a JSON workflow against local browsers"
    )
    parser.add_argument(
        "plan", nargs="?", type=Path, help="Omit to use the isolated demo app"
    )
    parser.add_argument(
        "--engines",
        default="chromium,blood",
        help="Ordered list of chromium, blood, servo, playwright (CDP) or native (Playwright launch). First is reference.",
    )
    parser.add_argument("--out", type=Path, default=Path("runs") / str(time.time_ns()))
    parser.add_argument(
        "--delta", type=int, default=0, help="Allowed channel difference per pixel"
    )
    parser.add_argument(
        "--ratio", type=float, default=0, help="Maximum fraction of flagged pixels"
    )
    parser.add_argument(
        "--allow-replay",
        action="store_true",
        help="Repeat a custom plan with clicks on a disposable local app",
    )
    parser.add_argument(
        "--matcher",
        choices=["rgb", "playwright"],
        default="rgb",
        help="Exact RGB by default or optional Playwright PNG comparator",
    )
    args = parser.parse_args()
    engines = args.engines.split(",")
    if not set(engines) <= {
        "chromium",
        "blood",
        "servo",
        "playwright",
        "native",
    } or len(set(engines)) != len(engines):
        parser.error("Use unique engine names")
    if not 0 <= args.delta <= 255 or not 0 <= args.ratio <= 1:
        parser.error("Expected pixel delta 0..255 and ratio 0..1")
    if args.out.exists():
        parser.error("Choose a new output directory")
    plan = None
    if args.plan:
        try:
            plan = json.loads(args.plan.read_text())
            validate(plan)
        except (OSError, KeyError, ValueError, TypeError) as error:
            parser.error(str(error))
    print("Results", args.out)
    try:
        return (
            0
            if compare(
                engines,
                plan,
                args.out,
                args.delta,
                args.ratio,
                args.allow_replay,
                args.matcher,
            )
            else 1
        )
    except ValueError as e:
        parser.error(str(e))


if __name__ == "__main__":
    raise SystemExit(main())
