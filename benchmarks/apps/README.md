# Flesh, Playwright and direct Chromium on the same Mac

**Flesh finished 120/120, including all 24 inventory edits.** In the [new recording](macos-nested-session.json.gz) each of the three drivers completed all 120 jobs, with one correct submission, one committed record, the expected readback and the expected final page for each visit. Flesh finished sooner than each Chromium driver on **all 120 matched visits**, both including and excluding page opening.

## After the nested scrolling fix

One uninterrupted session ran from 03:27 to 03:30 UTC on 29 December 2026. The [comparison verifier](checks/scroll.py) checks the original and new recordings against the same app files, framework bundles, client, comparator drivers, Chromium executable, ordered assignments and delays. Only the Flesh build, build selection and offline verifier changed. Each session used separate ledgers. All 360 timed visits ran sequentially, with six launch orders and no automatic write retries. Memory pressure was normal at each launch and at handoff.

| Measure | Flesh | Playwright + Chromium | Direct Chromium |
| --- | ---: | ---: | ---: |
| Correct visits | 120/120 | 120/120 | 120/120 |
| Sum of visit times | 18.23 s | 37.35 s | 38.03 s |
| No added delay, median / p95 | 70.75 / 103.66 ms | 213.85 / 337.58 ms | 224.89 / 360.29 ms |
| 40 ms per API request, median / p95 | 216.90 / 301.83 ms | 358.33 / 526.60 ms | 360.13 / 542.09 ms |
| Actions alone, median across delays | 109.67 ms | 213.20 ms | 228.24 ms |
| Process ready, median of six launches | 6.39 ms | 265.68 ms | 133.54 ms |
| Median process-tree physical footprint | 148.00 MiB | 183.42 MiB | 83.92 MiB |
| Median summed RSS | 162.47 MiB | 449.47 MiB | 323.91 MiB |

Flesh used **51.2% less visit time than Playwright** and **52.1% less than direct Chromium**. The median of per-visit reference time divided by Flesh time was 3.24× and 3.33× without extra delay, and 1.64× and 1.71× with the added delay. Those are paired ratios. The sum measures time from page reset through receipt of the final UI fields, excluding launch, diagnostics and verification. It differs from session wall time. Each physical footprint is a snapshot after a visit. RSS can double-count shared pages. Direct Chromium had the smallest physical footprint.

### Time by workflow

Medians in milliseconds, shown without / with 40 ms added to each API request. Each cell covers 12 assignments at each delay.

| Workflow | Flesh | Playwright + Chromium | Direct Chromium |
| --- | ---: | ---: | ---: |
| React inbox | 87.40 / 218.65 | 210.85 / 343.53 | 226.59 / 358.39 |
| Vue checkout | 103.59 / 298.39 | 334.45 / 520.33 | 354.66 / 526.11 |
| Inventory | 70.75 / 212.64 | 198.18 / 323.69 | 194.43 / 328.32 |
| CodeMirror editor | 70.10 / 197.69 | 236.47 / 357.08 | 227.60 / 344.01 |
| Calendar | 39.64 / 227.76 | 213.39 / 389.95 | 201.79 / 393.62 |

### Why the inventory job now passes

The [input adapter](../../flesh/engine/flesh_input.blood) uses the engine's native scrolling when a control is offscreen or clipped. It scrolls ancestor containers from the inside out, lets event handlers run and rechecks stable geometry and the hit point. The [batch runner](../../flesh/src/batch.blood) requires the locator to still match the pinned node before dispatch. Use a record-specific selector on recycled rows. A generic reference can still point to the same node after the record it represents has changed.

In a [separate nine-case check](macos-nested-panels.json.gz), all three assignments passed in each of the original layouts. For S1395 the target center began at y = 11,767 px. Flesh moved the panel 11,434 px, left the page at zero and hit the correct button at y = 333 px inside the panel's 180–485 px bounds. The unchanged app saved the count from 15 to 28. The two controls also passed with a document scrollbar and with the app revealing the target first. Neither modification is present in the 360 timed visits.

[Before the fix](evidence/inventory-flesh.png) · [After the fix](evidence/inventory-flesh-nested.png) · [Playwright reference](evidence/inventory-playwright.png)

Both final screenshots show the correct receipt. Flesh lost the sticky column headings at the top of the scrolled table. Chromium kept them visible. The inventory images differed by more than 16 in at least one RGB channel at 39,651 of 836,000 pixels (4.74%). This comparison has no visual pass threshold. The Playwright PNG was identical in both recordings.

### How much did the change cost?

The original and new primary sessions had different latency on delayed visits, so a [separate experiment](macos-nested-overhead.json.gz) alternated the two actual Flesh executables in one session. It kept only the 96 assignments that succeeded on the original build. Both builds passed all 96, plus six warmups each. The old executable ran first in three blocks and second in three. The [launcher and verifier](checks/overhead.py) check both executable identities and the same fixtures. These visits are excluded from the three-driver score.

| Added delay | Pairs | Before, sum | After, sum | Median change per pair |
| --- | ---: | ---: | ---: | ---: |
| None | 48 | 3.513 s | 3.494 s | −0.009 ms |
| 40 ms per request | 48 | 11.341 s | 11.455 s | +1.821 ms |
| Combined | 96 | 14.854 s | 14.949 s | +0.019 ms |

Total time increased **0.64%**. The change ranged from −2.44% to +2.96% across six blocks. The new build won 46 of 96 pairs. This sample supports keeping the speed advantage over both Chromium stacks. It cannot establish zero overhead.

### Safety and remaining differences

- The main session included 18 warmups, 15 screenshot visits, 12 deliberate failures and 18 capability checks outside the timed set, for 423 distinct cases. The server audit caught all 12 failures. A wrong or duplicate write could still look successful in the UI. A lost receipt after a write never triggered a replay.
- The [scroll tests](../../flesh/test_scroll.py) cover two nested panels, both axes, returning to the first row, stable geometry, clipped and blocked controls, and changed records and locators. The [native click cases](../agent-loop/macos-flesh-races-nested.json.gz) produced zero unintended writes or trailing clicks. The [five-mode regression](../agent-loop/macos-flesh-nested.json.gz) passed 100 saves and 20 probes plus four warmups.
- Both Chromium drivers reached shadow controls, frame contents and file inputs. Flesh did not. The keyboard picker still differs. Keep Chromium for those paths, visual comparison and release checks. Limit Flesh to trusted local content. The five apps use production libraries with synthetic jobs and data.
- The resource guard interrupted [one earlier attempt](macos-nested-partial.json.gz) and [a second](macos-nested-partial-2.json.gz). The verifier checks 67 and 171 recorded cases respectively, including their expected faults. An interrupted archive can omit a visit in progress. Neither attempt contributes timings or scores. Fresh sessions used independent origins and case IDs.

### Build provenance

The [build record](evidence/nested-build.json) identifies both binaries. The single-worker Blood build hit a conservative local storage reserve after it emitted 278 LLVM units and 21 native objects. The continuation used the same Apple Clang 21 release settings, reproduced all 21 existing objects byte for byte and compiled the remaining 257 from the original staged units. It linked in staging order and passed the signature, version and dependency checks. The grouped executable links only to macOS `libSystem`. A second clean build was not performed.

The [source patch](evidence/pre-scroll-source.patch) and [harness patch](evidence/pre-scroll-harness.patch) describe how the current sources differ from the archived control. Both point back to the previous version. The primary application scripts, matrix, Chromium drivers, client and server are unchanged.

## Original session before the scrolling fix

Before the fix, Flesh was faster on every one of the 96 matched successful visits. It missed every inventory edit. Trying all five apps with Flesh took 86.91 seconds of visit time for 96 correct records. Playwright using Chromium finished all 120 in 36.32 seconds. Direct Chromium finished all 120 in 37.51 seconds.

This is a local benchmark of five purpose-built apps using production browser libraries and synthetic data. No customer sites or accounts were involved. The [primary recording](macos.json.gz) contains the raw receipts, per-process memory, server ledgers, input fingerprints and screenshots. The [earlier benchmark](../agent-loop/README.md) and the [original lab](../../README.md) have different controls and timings.

Across the four supported apps, Flesh saved 16.07 seconds compared with Playwright. Inventory cost an extra 66.66 seconds. In a [separate routing experiment](macos-routing.json.gz), deciding which driver to use **before the visit** cut total time by 24.6% in the original order and 33.7% when independent jobs could be grouped. Both strategies completed every job.

### Original same-session comparison

One Apple Silicon Mac running macOS 27.3, one Python coordinator, one loopback server and one continuous run from 01:25:17 to 01:29:25 UTC on 29 December 2026. Only one automation stack ran at a time. The six blocks used every permutation of the three drivers exactly once. Each block started a fresh process for each driver, ran one verified warmup and measured 20 visits. Every visit started with fresh page and network state. The same assignment and API delay appeared once per driver, with its own unguessable backend key. Screenshots and failure injections used separate processes.

| Measure | Flesh | Playwright + Chromium | Direct Chromium |
| --- | ---: | ---: | ---: |
| Correct workflows | 96/120 | 120/120 | 120/120 |
| Process ready, median of six launches | 6.47 ms | 277.06 ms | 147.27 ms |
| No added delay, median / p95 | 77.81 / 103.06 ms | 227.18 / 332.52 ms | 230.18 / 370.54 ms |
| 40 ms per API request, median / p95 | 207.20 / 284.87 ms | 353.56 / 479.14 ms | 371.99 / 514.40 ms |
| Median physical footprint | 148.89 MiB | 182.24 MiB | 82.97 MiB |
| Median summed RSS | 163.23 MiB | 448.56 MiB | 322.94 MiB |

Speed and memory rows use only the 96 matched successes, 48 per delay. Each clock starts before reset or context creation and ends when the client receives the final UI fields after the app reads the saved record. The independent ledger audit, memory sampling and screenshots are outside it. Launch covers spawning the process and initializing the driver. The total visit times in the opening paragraph include failures, exclude setup, and sum per-visit clocks. They are not wall-clock durations of the session.

The paired median time ratio, computed as each Playwright duration divided by its matched Flesh duration, was **3.32× locally** and **1.76× with 40 ms per API request**. Direct Chromium gave 3.45× and 1.78×. The application makes three to five API calls per visit. The added time is server response latency. No driver sleeps for it. The sample has 12 different assignments per app, each tried under both delays. At this size the per-app tail is sensitive to individual visits.

The result also holds after subtracting opening time from each matched visit. Flesh finished the actions faster on all 96 pairs against each reference. Median action time across the two delays was 112.59 ms for Flesh, 222.34 ms for Playwright and 231.29 ms for direct Chromium.

Physical footprint is Darwin's current footprint summed across the driver's process tree after each visit. RSS can count shared pages more than once. These are snapshots and can miss transient peaks. Flesh ran alone. The Chromium arms each had a Node process and four Chromium processes in the measured snapshots. The median Node footprints were 109.14 MiB with Playwright and 17.71 MiB with the small direct driver. The shared Python harness and server are outside all three figures. Reducing driver overhead explains why the direct stack had the smallest measured physical footprint.

### Workflow results

The times below are median milliseconds with zero / 40 ms added per API request. The inventory failures receive no speed credit.

| App and task | Flesh | Playwright + Chromium | Direct Chromium |
| --- | ---: | ---: | ---: |
| React inbox, search 120 tickets, edit a controlled field and resolve | 86.53 / 208.15 | 209.75 / 336.62 | 229.35 / 346.85 |
| Vue store, update quantity, reject one coupon, apply another and order | 102.77 / 281.47 | 329.91 / 476.89 | 358.94 / 504.51 |
| Inventory, sort 240 rows and correct an offscreen SKU | 0/24 saved | 198.93 / 306.00 | 197.46 / 323.96 |
| CodeMirror, insert a decision, undo, redo and publish the full memo | 69.19 / 190.22 | 235.78 / 342.44 | 232.16 / 338.82 |
| ES module calendar, persist a draft across navigation and book it | 38.75 / 205.67 | 212.19 / 373.46 | 198.36 / 386.97 |

Flesh ran the grouped [standalone executable](../../flesh/README.md) with Blood Browser 0.1.12. Its runtime had an empty home and no tools on its PATH. Both reference arms used the same sandboxed Chromium 161.0.8219.4 headless shell, Playwright revision 1260. [Playwright Core 1.66.1](chromium.mjs) uses its normal locators and actionability checks. The [direct driver](direct.mjs) uses Node's built-in modules, a private Chrome DevTools Protocol pipe, a fresh browser context and real input commands. It checks stable bounds and the target under the pointer. It has a narrower contract than Playwright and uses different launch flags. The results compare complete stacks. They cannot isolate JavaScript execution speed or establish general browser equivalence.

### Correctness and visual differences

- [The independent oracle](cases.py) checks the initial prompt, exact fields and final UI, submitted payloads, every committed record, quote requests, readbacks, navigation counts and cookie isolation. The server joins request handlers before the final audit. All 24 missed inventory clicks stopped after sorting and before any submission. Their median duration was 3.03 seconds.
- The four [faults](server.py) per driver were a wrong record with a lying readback, a duplicate commit, a lost confirmation after commit and a version conflict. The independent audit caught all 12. Each driver reported success on the first two. Each lost confirmation left one commit. No conflict wrote anything. Never automatically replay a failed action that might already have committed.
- All three stacks passed ten small page probes covering modules, dynamic import, Web Storage, IndexedDB, a worker, canvas readback, frame messaging, shadow DOM, ResizeObserver and email validity. These sample individual behaviors. A working page feature does not guarantee that the driver can target it.
- Both Chromium drivers clicked controls inside an open shadow root and a same-origin frame. Flesh failed with a CSS selector and with a role and accessible name. The Flesh tool catalog has no file-input action. The Chromium drivers read the same small local test file into the fixture. The popup handshake succeeded in all three, which leaves tab selection and management untested.
- ArrowDown followed by Enter selected the second option only in Flesh. Playwright's native selection API succeeded on that same control. Treat this keyboard difference as a compatibility gap.
- On the four successful app pairs, one 1100 × 760 screenshot each differed from Playwright at 4,727 to 11,350 pixels where at least one RGB channel differed by more than 16 (0.57% to 1.36%). There was no pixel pass threshold. Inventory ended in different states and was excluded. Compare final rendering in Chromium.

### Isolating the scrolling failure

The example assignment is SKU S1395. [Flesh's screenshot](evidence/inventory-flesh.png) shows the first five rows after sorting. [Playwright's screenshot](evidence/inventory-playwright.png) shows the scrolled panel, the requested SKU and the confirmed change from 15 to 28 units. These are the two original PNGs from the recording.

The [panel experiment](followup/study.py) measured the target center, panel bounds, panel and page offsets, hit test and actual clicked SKU for three assignments. With the original nested panel, Flesh completed 0/3. With a document-level scrollbar it completed 3/3. With the same panel and the app calling `scrollIntoView` on the assigned SKU, it completed 3/3. Both Chromium drivers completed all nine each. These variations diagnose the failure. They do not change the original score.

The earlier [Flesh input adapter](../../flesh/engine/flesh_input.blood) scrolled only the page viewport. The fix uses the pinned engine’s native helper for scrolling ancestor containers. The routing and queue results below describe the older build.

## Original cost of switching browsers

The [routing test](checks/routing.py) used fresh assignments on the same Mac. Each block ran four ten-job queues. Each queue included every app at both API delays. Each strategy ran once in each position across four blocks. There was one active automation stack at a time. The clock included job scheduling, every launch, every shutdown, page work, checking server records and process memory sampling. Setup of the shared server, host health checks and offline auditing were outside this clock.

| Strategy | Starts per queue | Correct jobs | Median ten-job queue | Total, four queues | Highest post-job physical footprint |
| --- | ---: | ---: | ---: | ---: | ---: |
| Playwright + Chromium throughout | 1 | 40/40 | 3.704 s | 14.838 s | 201.28 MiB |
| Direct Chromium throughout | 1 | 40/40 | 3.548 s | 14.663 s | 103.93 MiB |
| Choose upfront, keep order | 5 | 40/40 | 2.800 s | 11.194 s | 181.42 MiB |
| Group independent jobs by driver | 2 | 40/40 | 2.350 s | 9.833 s | 184.34 MiB |

In both mixed queues, Flesh handled 32 jobs and Playwright handled eight inventory jobs. Both finished sooner than Playwright alone in all four matched blocks. Grouping beat keeping order in three of four. The savings percentages use summed wall time. These results depend on the workload mix and on knowing the route in advance. A workflow with dependencies must retain its order. There was no automatic fallback after dispatch, and this benchmark does not install a router in the application.

## Original 100-ticket React queue on one page

Each browser kept one tab and one React root open. A Next ticket button loaded a new assignment, remounted the keyed editor, filtered 120 tickets and saved one new note and status. Every ticket used an independent backend key. There was no added API delay. The first visit verified the initial load. The remaining 99 include the Next ticket action, data load, search, edit, submission and readback. Memory was sampled on all 100.

| Driver | Verified | Median / p95 per transition | Median physical footprint | Highest sampled footprint |
| --- | ---: | ---: | ---: | ---: |
| Flesh | 100/100 | 76.27 / 87.51 ms | 172.56 MiB | 232.19 MiB |
| Playwright + Chromium | 100/100 | 177.73 / 180.12 ms | 259.97 MiB | 267.15 MiB |
| Direct Chromium | 100/100 | 210.63 / 231.32 ms | 167.01 MiB | 173.85 MiB |

Flesh won all 99 matched transitions against each reference. Its sampled footprint rose and fell substantially. One run per stack cannot establish long-term memory behavior. These supplemental queues ran on the same Mac in **separate guarded windows**. Keep these numbers separate from the uninterrupted main study.

The guard stopped the [first follow-up](macos-followup.json.gz) after the panel and gesture cases and 70 direct Chromium saves. It later stopped a [second run](macos-session.json.gz) after all 100 Flesh saves and 46 Playwright saves. The first incomplete queue had one more data fetch. The second ended before the final memory sample. All submitted records in both interrupted queues were checked. Neither partial queue contributes to the table. The [Playwright](macos-playwright-session.json.gz) and [direct Chromium](macos-cdp-session.json.gz) reference queues used new origins and fresh ledgers. No interrupted operation was retried.

## Evidence and reproduction

The main experiment uses Python 3.12 with Pillow, Node 26.15.0, the existing [agent-loop lockfile](../agent-loop/package-lock.json), the matching headless shell in the shared Playwright cache and the grouped Flesh build. [Pinned inputs](inputs.py) include React and React DOM 19.3.1, Scheduler 0.28.0, Vue 3.5.48 and CodeMirror 5.65.20. The live runner reads only the selected browser assets from integrity-checked public npm archives in memory. It serves those files locally. The offline checks require no network or browser launch.

From the repository root, check the recordings and evidence tests with the following commands.

```sh
.venv/bin/python -B benchmarks/apps/audit.py benchmarks/apps/macos-nested-session.json.gz
.venv/bin/python -B benchmarks/apps/checks/scroll.py benchmarks/apps/macos-nested-session.json.gz --partial benchmarks/apps/macos-nested-partial.json.gz --partial benchmarks/apps/macos-nested-partial-2.json.gz
.venv/bin/python -B benchmarks/apps/checks/panels.py benchmarks/apps/macos-nested-session.json.gz benchmarks/apps/macos-nested-panels.json.gz
.venv/bin/python -B benchmarks/apps/checks/overhead.py benchmarks/apps/macos-nested-session.json.gz benchmarks/apps/macos-nested-overhead.json.gz
.venv/bin/python -B benchmarks/apps/audit.py benchmarks/apps/macos.json.gz
.venv/bin/python -B benchmarks/apps/checks/session.py panels benchmarks/apps/macos.json.gz benchmarks/apps/macos-followup.json.gz
.venv/bin/python -B benchmarks/apps/checks/sustain.py verify benchmarks/apps/macos.json.gz benchmarks/apps/macos-session.json.gz benchmarks/apps/macos-playwright-session.json.gz benchmarks/apps/macos-cdp-session.json.gz
.venv/bin/python -B benchmarks/apps/checks/routing.py verify benchmarks/apps/macos.json.gz benchmarks/apps/macos-routing.json.gz
.venv/bin/python -B benchmarks/apps/test_audit.py
```

For a new experiment on a cool Mac with normal pressure and stable host memory, use fresh filenames. Monitor resources throughout. The first command runs the primary test, the second isolates scrolling and the third compares the builds. The third requires the original executable at `build/flesh/grouped-pre-nested` and the new build at `dist/flesh`. All launch one browser at a time and use a disposable loopback server.

```sh
.venv/bin/python -B benchmarks/apps/run.py new-apps.json.gz
.venv/bin/python -B benchmarks/apps/checks/panels.py new-apps.json.gz new-panels.json.gz --record
.venv/bin/python -B benchmarks/apps/checks/overhead.py new-apps.json.gz new-overhead.json.gz --record
```

The older queue and routing studies are separate, optional experiments.

```sh
.venv/bin/python -B benchmarks/apps/followup/study.py new-apps.json.gz new-followup.json.gz
.venv/bin/python -B benchmarks/apps/followup/study.py new-apps.json.gz new-followup.json.gz --verify
.venv/bin/python -B benchmarks/apps/checks/routing.py record new-apps.json.gz new-routing.json.gz
```

An interrupted run preserves its partial archive. Check the ledger before any further action. The main verifier checks the current harness fingerprints, process trees, schedule, case identities, receipts and stored images. A structurally valid run can still contain workflow failures. Read the scores as well as the verifier exit status. The recordings establish what this local harness observed and are not signed attestations.
