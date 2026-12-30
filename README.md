# Agent Browser Lab

A local test runner and benchmark suite for agents developing web applications. Run the same steps through Blood Browser, Chromium or Servo. Check the intended outcome before crediting speed. The direct paths work without Playwright. Playwright is available as a reference driver and an optional image comparator.

![Blood completed a verified local save in 27.2 ms versus 268.6 ms for Playwright and Chromium. All 24 screenshot comparisons passed. Blood also triggered an unwanted button in a separate keyboard test.](docs/verdict.png)

Download and open [the offline report](docs/report.html) to compare real captures. It includes no remote assets.

## Decision

**Use Blood for early feedback on verified workflows. Keep Chromium and Playwright for final checks.** The current runner implements a small subset of browser testing. The next target is a single command that selects the fastest implementation with demonstrated coverage for a given test.

The 9.88× result compares direct Blood with a normal Playwright Chromium launch on one synthetic web app. We measured 24 warm visits on each setup. Every visit used a fresh local server, navigated, made two clicks, stored a record over HTTP, read the saved result and retrieved a PNG. A separate server check confirmed the correct record. The clock excluded launch and offline image scoring. Both screenshots and timings are reproducible from the linked evidence. Versions and CPU policy matter.

| Question | Observed result |
| --- | --- |
| Did Blood meet the full 10× target? | 9.88× against Playwright’s ordinary Chromium launch. 6.79× against direct Chromium and 11.44× against Playwright over CDP in a separate run. |
| How similar did it look? | 24 of 24 native comparison images passed Playwright defaults. Zero matched every RGB value. All examples repeated one page at one size. |
| Can the same buttons be trusted? | Blood clicked Pause on Space release after a focus change in three of three tests. Chromium and Servo made no click. |
| Can Servo replace both? | Servo saved the expected record in every visit. Its images failed the default comparison on this demo. |
| Does C++ solve it? | On a different click-and-wait task with Blood, C++ direct took 13.30 ms against direct JavaScript at 14.04 ms. A client rewrite alone cannot fix browser input behavior. |

The tested Linux setup used Blood 0.1.3, Chromium 156.0.8078.79, Servo 0.9.0, Python 3.12, Python Playwright 1.62.0 and Node Playwright 1.62.1. The save study ran on one CPU on a shared host. The host and OS caches were warm. It did not measure an agent model, internet latency or a production site.

## Quick start

Run from the repository root on Linux with Python 3.11 or newer and your own installed browser builds. Set CHROMIUM_BIN, BLOOD_BIN and optionally SERVO_BIN to the absolute executable paths. The defaults are chromium, blood-browser and servoshell on PATH. The additional benchmarks need Node 20 or newer. Install Python dependencies into a virtual environment.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install '.[reference]'
npm ci --ignore-scripts
export CHROMIUM_BIN="$(command -v chromium)"
export BLOOD_BIN="$(command -v blood-browser)"
agent-browser-lab --engines native,blood --matcher playwright
```

For just the direct drivers, install with `python -m pip install .` and use `agent-browser-lab --engines chromium,blood`. This defaults to exact screenshot matching. Expect a nonzero result when any pixel differs. For Linux x64, a pinned Blood Browser download with checksum is shown in [the CI workflow](.github/workflows/test.yml). See [Servo setup](benchmarks/servo/README.md) for the Rust build.

### Apple Silicon smoke test

Use Python 3.11 or later and Node 20 or later. From the repository root, install the pinned drivers and the matching Chromium headless shell. The last command tests a real save through direct Chromium and Playwright and requires an exact screenshot match.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[reference]'
npm ci --ignore-scripts --no-audit --no-fund
PLAYWRIGHT_SKIP_BROWSER_GC=1 ./node_modules/.bin/playwright install --only-shell chromium
export CHROMIUM_BIN="$HOME/Library/Caches/ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-mac-arm64/chrome-headless-shell"
LAB_ENGINES=chromium,playwright make e2e
```

To include Blood, set `BLOOD_BIN` to the verified macOS arm64 executable from [Blood 0.1.3](https://github.com/context-dot-dev/blood-browser/releases/tag/v0.1.3) and run `LAB_ENGINES=chromium,playwright,blood make e2e`. The demo uses Arial when Liberation Sans is unavailable so both Chromium paths use the same fallback on macOS. The published timings and captures are from Linux. The CPU-pinned benchmark scripts require Linux.

### One interface

| Engine option | Implementation |
| --- | --- |
| chromium | Direct Chrome DevTools Protocol (CDP) commands |
| blood | Same direct command client using Blood Browser |
| native | Playwright launching the configured Chromium executable |
| playwright | Playwright attached to Chromium over CDP |
| servo | Servo using WebDriver |

The first engine supplies the visual reference. All engines must meet every text assertion independently. The command writes results.json and screenshots to a new directory under runs. It exits 0 on success, 1 on a failed check or unavailable browser and 2 for invalid arguments. With one engine the runner captures evidence without comparison. A working comparison needs two engines and at least one screenshot.

* `--matcher playwright` uses the version-pinned Playwright Core PNG comparator. This is an internal API.
* `--delta 16 --ratio 0.001` allows 0.1% of pixels to have any color channel differ by more than 16 levels. This separate rule has no perceptual filtering. Choose tolerances before testing.
* `--out runs/my-test` preserves all output in a new directory of your choice.

### Your local application

Copy [the example plan](examples/local.json) and adapt the CSS selectors and text. The default demo starts its own temporary server. For a custom plan, start your application separately. Only use trusted local fixtures with resettable data.

```sh
agent-browser-lab examples/local.json --engines chromium
agent-browser-lab examples/local.json --engines native,blood --allow-replay --matcher playwright
```

A plan specifies a loopback HTTP URL, exact text checks, CSS selector clicks and optional screenshots. Each click requires a unique target whose center is reachable. The direct drivers can still misclick when a page moves after the last check. The built-in demo verifies its own server state. Custom plans only verify the page assertions you specify. Reading textContent does not prove that a person can read every character. Use application-specific verification for durable changes.

**Replay safety.** Each engine gets a new browser profile. A custom application's database is shared unless you isolate it. Only opt into replay for disposable, repeatable scenarios. The runner visits your local app on each requested engine and has no general network isolation of its own. A page can request other resources. Use a disconnected environment for sensitive testing. Never run untrusted code or point a test at a live account.

## Tests and evidence

```sh
make test
make verify
LAB_ENGINES=chromium,playwright,blood make e2e
python3 docs/build.py
```

The unit suite includes deliberate mismatches and missing-browser cases. The live integration test requires successful saves and correctly formed PNGs. It checks exact rendering between two Chromium paths and records other engines' differences separately. Use the CLI for a strict cross-engine pass or fail. The hosted workflow runs these checks without write access to repository contents.

| Folder | What to explore |
| --- | --- |
| [agent_browser](agent_browser) | Python CLI, direct drivers, optional Playwright adapters and a small test app |
| [benchmarks/checkout](benchmarks/checkout) | Verified save with [native](evidence/native) and [four-way](evidence/checkout) results |
| [benchmarks/assignment](benchmarks/assignment) | Timing, moved rows and repeat checks with [captured evidence](evidence/assignment) |
| [benchmarks/driver-lab](benchmarks/driver-lab) | C++17 and JavaScript drivers with matched returned records |
| [benchmarks/servo](benchmarks/servo) | Rust engine, 72 assignment trials, screenshots and the keyboard case |
| [evidence/keyboard](evidence/keyboard) | Three recorded repetitions on Chromium and Blood |
| [experiments/rattle](experiments/rattle) | Feasibility and acceptance cases. No runtime score |

## Bloodwright comparison

[Agent loop experiment](benchmarks/agent-loop/README.md) compares Playwright Core and Bloodwright on one Chromium build. It separates the cost of driving a browser from the cost of sending an agent a full observation after each step. Cases include a stale button, false success, a double write and a failure after a confirmed save. The isolated experiment leaves the original browser and image comparator pins unchanged.

[Flesh](flesh/README.md#grouped-build-results) puts an MCP server, a native driver and Blood Browser 0.1.12 into one Apple Silicon executable. The nested scrolling build passed 100 saves in five modes, 20 fault probes and 11 additional click cases on trusted local pages. The [recordings](benchmarks/agent-loop/README.md#standalone-flesh) are separate from the Linux study.

In the [five-app comparison](benchmarks/apps/README.md), all three drivers completed 120/120 workflows. Flesh reached all 24 inventory rows missed by the earlier build. It finished every matched visit sooner than both Chromium drivers, using 18.23 seconds of visit time versus 37.35 with Playwright and 38.03 with direct Chromium. Keep Chromium for visual checks, frames, shadow controls, file inputs and release verification.

Run `make agent-checks` for the offline checks and a paired reanalysis of the published benchmark. The experiment directory contains separate setup and replay instructions for live runs.

## Release criteria

Run the same representative application workflows on the developer machine and CI. Include keyboard input, moving lists, media, mobile layouts, slow data, errors and rejected actions. Require zero unintended writes and complete agreement on every mandatory assertion. Measure median and tail latency including retries, plus startup as a separate result. Claim 10× only for explicitly named workflows meeting a 90% reduction against an optimized reference. Different rendering engines can have conflicting behaviors, so define a reference per test.

The current runner supports one desktop viewport, a single page, exact text and clicks. It has no full locator semantics, frames, media controls, downloads, recording, tracing or comprehensive browser conformance suite. Building a new renderer or claiming compatibility with the full Playwright API remains outside this prototype.

## License

[MIT](LICENSE) for the original lab. [Third-party licenses](THIRD_PARTY.md) cover the engines, toolchains and dependencies separately.
