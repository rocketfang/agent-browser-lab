# Bloodwright and the cost of driving a browser

**Keep Chromium as the reference renderer. Test a smaller driver and a smaller conversation with the agent first.** A runner, a driver and a rendering engine solve different problems. [Bloodwright](https://github.com/Thimorrow/bloodwright) uses the Blood language to drive browsers including Chromium. [Blood Browser](https://github.com/context-dot-dev/blood-browser) is a separate executable with its own behavior. A speedup in the first project says nothing about the second project's keyboard or pixel parity.

## What we could verify from the published data

Reviewed 27 December 2026. The [announcement](https://x.com/thimorrowr/status/2136869712935924174) led to four distinct comparisons. These are upstream measurements on Apple Silicon. They are separate from this lab's own trial.

| Question | Evidence | Interpretation |
| --- | --- | --- |
| Does the test harness start and finish faster? | [Runner data](https://github.com/Thimorrow/bloodwright/blob/5a7401996aa0c129503b4e8a4cb1b6b0fb045f65/evidence/runner.json) for 32 TypeScript cases, one worker, 20 pairs in each cache condition, no browser. | Warm p50 fell from 2,258 to 523 ms. Peak process-tree RSS medians fell from 348 to 63 MiB. These numbers cover test discovery, execution and reporting. |
| Does a real form get faster? | [Same Chromium workflow](https://github.com/Thimorrow/bloodwright/blob/5a7401996aa0c129503b4e8a4cb1b6b0fb045f65/evidence/workflow.json) with a warm form at 80.0 vs 112.6 ms. | About 1.41× with 342 vs 345 MiB for the process tree. The browser dominates memory here. |
| Does batching make an agent faster? | [MCP results](https://github.com/Thimorrow/bloodwright/blob/5a7401996aa0c129503b4e8a4cb1b6b0fb045f65/evidence/mcp.json) with Bloodwright at 33.4 ms and Playwright at 554.8 ms, or 33.3 ms with its settling wait off. | Fixed waiting explains most of the headline time gap on this form. The 272 vs 5,528 reply bytes reflect different information. Body text can be essential for a correct decision. |
| Which optimization changes suite cost? | [Six tests with one worker](https://github.com/Thimorrow/bloodwright/blob/5a7401996aa0c129503b4e8a4cb1b6b0fb045f65/evidence/suite.json) took 1,561 ms in separate Bloodwright processes, 633 ms with reuse, and 1,134 ms with Playwright. | Browser reuse reverses the ranking. Share the process and create a fresh [browser context](https://playwright.dev/docs/browser-contexts) per case. |

The calculation uses all 80 individual [runner measurements](runner-samples.json). Both implementations passed the 32 checks in every run with the same reported proof digest. Warm Bloodwright won 20 of 20 pairs. The ratio of the two warm medians is **4.32×**. Taking each pair's Playwright time divided by its Bloodwright time and then the nearest-rank median gives **4.20×**, with a 10th–90th percentile range of 2.83–6.62×. The cold paired median is 3.50×. The range describes the observations. It is not a confidence interval. The [upstream methodology](https://github.com/Thimorrow/bloodwright/blob/main/bench/README.md) notes concurrent load. The runner table is a numeric projection of that repository's measurements. Keep these numbers separate from its [compatibility inventory](https://github.com/Thimorrow/bloodwright/blob/main/PORT.md), where listing a test does not establish it passed.

One result is particularly relevant to the [C++ driver experiment](../driver-lab/README.md). For ten submissions on a single page, the [upstream series experiment](https://github.com/Thimorrow/bloodwright/blob/main/bench/README.md) reports 327.62 ms in Blood and 330.21 ms in direct TypeScript with sequential waits. Allowing independent waits to overlap brought those to 40.87 and 44.14 ms. The large difference came from scheduling. Keep writes and their dependent checks ordered.

## Reproduce the comparison

The offline tests and the paired-data calculation use only Node built-ins. From this directory run `node --test protocol.test.mjs` and `node verify.mjs`.

The live experiment has an independent npm lockfile. Use Node 25.9 or newer on macOS or glibc Linux and the matching Playwright headless shell. The local fixture starts on a random loopback port. There are no application URLs, credentials or reusable browser profiles to supply.

```sh
cd benchmarks/agent-loop
npm ci --ignore-scripts --no-audit --no-fund
# Needed only if revision 1260 is absent from the shared Playwright cache
PLAYWRIGHT_SKIP_BROWSER_GC=1 ./node_modules/.bin/playwright-core install --only-shell chromium
npm run bench -- /tmp/agent-loop-sample.json 4
npm run verify -- /tmp/agent-loop-sample.json
```

Choose an unused output path. Use an even number of blocks from 2 through 12. Supply an absolute `PLAYWRIGHT_BROWSERS_PATH` for a nonstandard shared cache. Both drivers receive the same shell path and the run records the binary hashes. The original study keeps its older locked comparator. Installing this experiment does not change the primary runner.

## How to read the scores

Every block alternates which driver starts first. Each driver does a first save, then five measured visits per mode. Bloodwright's mode order rotates. The fixture changes two control labels and contains sixteen other choices. Each visit starts in a new context and checks for leaked cookies. The four ordered operations choose a site, verify the selection, confirm it and verify the final label.

| Mode | Commands | Information returned during the four actions |
| --- | --- | --- |
| playwright | Direct Playwright Core | Locator clicks and explicit page conditions. No JSON-lines transport. |
| step-full | Four separate calls | A full control summary after each step |
| step-delta | Four separate calls | Revisioned changes, with full replacements allowed |
| batch-delta | One call | A single final update |
| batch-none | One call | Only an execution receipt. Use for predetermined steps with an independent oracle. |

The action clock includes the driver calls, waits and any update reconstruction. Opening the context, loading the page and initial observation are timed separately. The fresh full observation used to audit reconstruction is outside the action clock. First-save samples include launch and setup, with driver libraries already imported in the parent. Reply sizes include the newline and exclude initial navigation and audit traffic. Playwright's native API has no directly comparable reply-byte count. An agent paying R milliseconds per external round trip could avoid approximately 3R on this four-action sequence. No model or network latency is injected.

The timings compare usable configurations. Playwright's predicate polling, the native driver's waits and their launch flags can differ. The test cannot isolate language cost. Only the Bloodwright rows compare wire formats. A delta is checked against the same driver's fresh summary, which can omit details available in a full accessibility tree. This protocol cannot certify screenshot equality. Keep the lab's [rendering and keyboard checks](../../README.md#tests-and-evidence) as separate gates.

## How the failure probes work

Each mode runs four negative cases once, in separate contexts after its driver's first block of timed visits. A four-block run has 100 measured saves and 20 negative cases. The verifier requires each mode and fault pair exactly once. The fixture records submitted values separately from stored records, so a single request that produces two records can be distinguished from a retry.

| Fault | Required evidence |
| --- | --- |
| Wrong destination | All four actions succeed and the page confirms River Bend. The server stores Other site. Reject the save. |
| Duplicate write | One submission creates two records despite a success message. Reject the save. |
| Failure after saving | A missing control fails after four completed actions. A fresh inspection shows confirmation, with one submission, one stored record and one readback. Do not repeat the write or click the next button. |
| Stale target | The same node survives a move. Replacing it is the only completed action in the tested sequence. The old reference fails and neither it nor the following button causes a write. |

The identity probe pins a Playwright element handle or a Bloodwright reference before moving the button. The two Bloodwright batch modes receive the replacement, stale click and trailing click together. Step modes stop dispatching at the first error. An ordinary CSS selector can resolve an identical replacement, so this check applies only to pinned nodes. The page changes its title synchronously on an unwanted click to catch it even before the server receives a request.

Version 2 reports include the action counts and observation types for each probe request. After an error the harness discards the previous state and makes a fresh read-only inspection. Audit traffic and negative cases are excluded from the timings. The original [seven-probe run](macos.json) remains readable as version 1 and does not establish coverage across all modes.

### Default for known steps

Use **`batch-delta` when the steps are known in advance and the application can independently confirm the outcome**. Use `step-delta` when an intermediate observation changes what to do next. Keep the Playwright reference for final validation.

The [27 December 2026 Apple Silicon run](macos-probes.json) used Bloodwright 0.1.1 and Playwright Core 1.66.1 with the same Chromium 161.0.8219.4. All 100 saves and 20 probes matched expectations. Run `npm run verify -- macos-probes.json` in this directory to check the recorded results.

Every mode reported success on the deliberately misdirected and duplicated writes. Only the independent ledger exposed them. In the post-save failure case, `batch-delta` reported four completed actions and no observation. One correct record existed. Check the server before deciding whether any further action is needed. The stale reference failed without a write in every mode.

The main benefit over `step-delta` was one request instead of four and 241 instead of 710 median reply bytes. Median action times were 81.40 ms for `batch-delta`, 82.13 ms for `step-delta` and 96.01 ms for Playwright. With page opening included, the two delta modes were within 0.1 ms of each other. Each fault ran once per mode on a synthetic page. The results do not establish a production failure rate or cover lost responses.

The [agent protocol](https://github.com/Thimorrow/bloodwright/blob/main/AGENT-PROTOCOL.md) permits up to 32 actions. This lab batches only known dependent steps and retains the partial completion count. Treat missing revisions, unknown removals, duplicated references, truncation and navigation as reasons to reacquire state. Never reconstruct missing updates by retrying a write. The offline verifier checks arithmetic, coverage and saved receipts. It cannot independently prove the original browser events from a JSON file.

## Further experiments in priority order

1. **Prevent wrong-row clicks under motion.** Extend the existing [assignment study](../assignment/README.md) with an overlay and a row swap between pointer down and up. Follow [Playwright actionability](https://playwright.dev/docs/actionability) and compare the clicked identity with the server's target. One unintended write disqualifies the path.
2. **Measure what summaries omit.** Compare [agent-browser snapshot diffs](https://agent-browser.dev/diffing) and [Chrome DevTools MCP](https://github.com/ChromeDevTools/chrome-devtools-mcp/blob/main/docs/tool-reference.md) on a transient error, a warning in body text and a dialog. Require identical answers before scoring compression. Include an explicit full-state refresh after a dropped reply.
3. **Separate readiness from delay.** Use [WebDriver BiDi navigation events](https://www.w3.org/TR/webdriver-bidi/#event-browsingContext-navigationAborted) to distinguish the intended document from an iframe load, redirect or superseded navigation. Require an application-specific success condition before scoring the task.
4. **Keep a strict fallback boundary.** Use Chromium for uncertain keyboard, focus or visual results. After an ambiguous write, reconcile the server record first. Only automatically rerun read-only steps. Report verified actions per second, unconfirmed outcomes and p95 latency together.
