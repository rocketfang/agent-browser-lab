# Verified local save

The default fixture is a fresh in-memory HTTP service for every visit. The browser loads a page, reads the server's empty state, makes two trusted clicks, posts a record and reads it back. The runner independently verifies the saved server record and retrieves a 960 × 600 PNG. No real data leaves the host.

From the repository root, install the optional Python reference dependencies and Node dependencies. Supply the engine paths described in the root README. These commands create new directories and fail rather than overwrite a previous run.

```sh
python3 -m benchmarks.checkout.measure runs/native --native-pair
python3 -m benchmarks.checkout.measure runs/checkout
```

The native pair alternates the order of ordinary Python Playwright launching Chromium with its sandbox enabled and direct Blood Browser. The four-way run rotates direct Chromium, direct Blood, Playwright attached to that Chromium build over CDP, and Servo using WebDriver. Four fresh launches per setup each contribute one excluded warm-up and six measured visits. Visits get their own empty server and browser origin. One browser process stays alive for each block. At 24 observations, the reported nearest-rank 95th percentile is observation 23 in sorted order.

The clock includes navigation to a new local URL, reads, clicks, waits, the server confirmation check and screenshot retrieval. It excludes process setup, server startup, image decoding, file writes and offline image scoring. Launch time covers initializing each client and browser before the warm-up. Times are shared-host observations from one pinned CPU on Linux. Compare medians only within a run. An agent model and remote network could dominate a real workflow.

The 144 measured visits are in [native](../../evidence/native) and [checkout](../../evidence/checkout). Within each setup all 24 PNGs were byte-identical. The included images.json files map each visit to the saved example and its measured SHA-256. The scorer accepts either the complete original directory or that compact representation. Run `make verify` to validate the hashes and recompute screenshot comparisons and medians. Every measured result here was successful on the save. A failed application step stops collection and produces no speed claim. The default Playwright PNG comparator and exact RGB are separate scores.

These runs cover one page at one desktop size. They cannot show parity across web applications, input methods or rendering engines. The direct click clients check the current center point, and Playwright locators additionally wait for actionability. Test deliberately moving targets before depending on coordinates.

## Opt-in visit journal

Add `--journal` to either collection command above with a fresh output directory.
Keep the same mode flags when reading the result. For example, this command
only reads saved timings, without a browser, server, image scorer or file writes.

```sh
python3 -B -m benchmarks.checkout.measure runs/native --native-pair --journal --score-only
```

The collector creates `attempts.jsonl` exclusively. The plan declares the run ID,
format and ordered engines. Each slot identifies the round, zero-based engine
position, engine and visit. Visit −1 is the excluded warm-up. A start is flushed
before the fixture opens. The finish records the outcome and observations.
The first error stops collection. Remaining slots are marked skipped. A crash
can leave an unresolved start or a truncated file. Never replay an uncertain write.

Keep the journal and `measurements.json` together. The collector writes the
run ID into each measured row only for journaled runs. It writes the measurements
file after browser teardown and journal close. Both scoring paths require the
two files to agree on run, visit order, actions, filenames and timings. Both
files must end with a newline. A complete-looking journal alone cannot earn
a score. These checks detect accidental mixing and interrupted writes. A flush
does not guarantee persistence after power loss or authenticate the files.

The ten intervals cover navigation including the viewport check, initial state,
Choose lookup and dispatch, selection check, Save lookup and dispatch, visible
confirmation, screenshot retrieval and the server ledger check. Only completed
schedules produce timing summaries. Phase medians and nearest-rank p95s are
computed separately and should not be added together. Image decoding, disk
writes, journal flushing and launch remain outside the task clock. Use the same
capture setting for every engine. Instrumentation overhead has not been measured.

The fixed fixture records received POSTs and accepted saves. A failure keeps the
observations at the error and after fixture teardown. A late record does not
change an indeterminate outcome. An empty snapshot cannot rule out a later
effect. A failed or interrupted run scores zero visits. Missing, repeated,
reordered and mixed-run records invalidate the comparison.

The offline audit checks recorded task evidence. Pixel comparison remains
separate in the usual `scored.json` after a complete collection. When only the
historical `measurements.json` exists, the audit reports saved task medians,
leaves attempt counts, POSTs and phase timings unknown, and awards no new scores.
