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
