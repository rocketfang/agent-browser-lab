# Flesh

Flesh is an experimental stdio MCP server for testing a trusted local web app. The executable hosts a real [Blood Browser 0.1.12](https://github.com/context-dot-dev/blood-browser/tree/a14972a33970b607dfe22ae0657918fe6bc9c643) page, JavaScript runtime and network thread. The client supplies actions and gets a receipt and optional page observation. One process owns one page.

In the [five-app session](../benchmarks/apps/README.md), Flesh completed **120/120 visits**, including all 24 inventory edits missed by the previous build. It took less time on every matched visit than either Chromium driver. Use these workflows for early feedback. Keep Chromium for release verification, visual checks, frames, shadow controls and file inputs.

## Grouped build results

The [nested scrolling build](../benchmarks/apps/evidence/nested-build.json) is 20,012,848 bytes. The [new five-mode recording](../benchmarks/agent-loop/macos-flesh-nested.json.gz) verified 100 saves, four warmups and 20 fault probes. The median open-plus-action time was 19.74 ms for `batch-delta`. The [11 click cases](../benchmarks/agent-loop/macos-flesh-races-nested.json.gz) had no unintended writes or tail clicks. One interrupted double-click had already committed on the first click. Always check the application's record before considering another write.

The compiler stopped at a local storage reserve after emitting all LLVM units. The [build notes](../benchmarks/apps/README.md#build-provenance) describe the continuation and checks. The previous executable and the original results below remain separate controls.

### First optimized build

The [optimized Apple Silicon build](../benchmarks/agent-loop/macos-flesh-native.json.gz) completed **100 verified saves in five modes**, plus four warmups. All 20 fault probes produced the expected outcomes. The 20,012,866-byte executable links only to macOS `libSystem`. It used no Node, Playwright, Chromium or child browser process. Its SHA-256 is `bd9358494c549f01658ffa7958de0ea0e30ab494dee13e0d6b3116cc09af0bf3`.

| Mode | Action p50 | Open + actions p50 | Open + actions p95 | Action calls | Median reply bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| step-full | 15.033 ms | 19.005 ms | 19.462 ms | 4 | 6,559 |
| step-delta | 14.792 ms | 18.925 ms | 19.195 ms | 4 | 1,147 |
| batch-delta | 15.039 ms | 19.011 ms | 19.314 ms | 1 | 363 |
| batch-none | 14.871 ms | 18.896 ms | 19.139 ms | 1 | 167 |
| batch-full | 14.969 ms | 18.964 ms | 19.266 ms | 1 | 1,652 |

**Use `batch-delta` for known steps with an independent record check.** It used 796 median request and response bytes against 2,258 for `step-delta`. It won 10 of 20 matched visits on total time and 7 on action time. Choose `step-delta` when what you see determines the next action. A success receipt alone missed all five incorrect writes and all five duplicate commits. The ledger caught all ten. Five post-save failures each left one commit. Five stale references left no writes.

### What changed from the compact prototype

The two recordings use the same harness, original HTML, engine revision and 100-visit order, with separate processes and unique ledgers. The figures below pool the 100 measured visits per build. Timing excludes launch and the independent audit. The two runs occurred in different sessions and changed optimization, platform bindings, input checks and font handling together.

| Measure | Compact development | Grouped optimized |
| --- | ---: | ---: |
| Warm open + actions p50 | 19.858 ms | 18.964 ms |
| Warm open + actions p95 | 20.095 ms | 19.339 ms |
| Open alone p50 | 14.881 ms | 4.026 ms |
| Actions alone p50 | 4.907 ms | 14.954 ms |
| First verified save from launch, four processes | 107.29–745.37 ms | 71.90–72.55 ms |
| Median post-save RSS | 260.16 MiB | 141.84 MiB |
| Median physical footprint | 238.61 MiB | 128.48 MiB |
| Highest recorded lifetime physical footprint | 273.41 MiB | 135.55 MiB |

Warm visit time fell 4.5% and median RSS fell 45.5%. The grouped build finished sooner in 99 of 100 corresponding visits. Its 19.011 ms `batch-delta` median compares with 70.998 ms for [Bloodwright with a separate Blood Browser](../benchmarks/agent-loop/README.md#flesh-with-a-separate-driver) and 149.973 ms for [Playwright on Chromium](../benchmarks/agent-loop/macos-probes.json). The earlier Bloodwright and Blood Browser pair used less RSS at 100.13 MiB in this mode. The Chromium study has no equivalent memory sample. The different drivers, engines, waits and host sessions limit what these comparisons can establish.

**Why the second click took longer.** In `step-delta`, median server time for the Confirm click rose from 2.26 to 13.47 ms. The [input adapter](engine/flesh_input.blood) waits for stable bounds across a completed frame. The [scheduler](https://github.com/context-dot-dev/blood-browser/blob/a14972a33970b607dfe22ae0657918fe6bc9c643/pkg/engine/web/page_tasks.blood#L96) uses 16.67 ms ticks. Faster opening can leave more of the current frame to wait through.

In a [separate timing experiment](../benchmarks/agent-loop/macos-flesh-pacing.json.gz) on a page with no server writes, a second click took 12.28 ms immediately after the first and 2.37 ms after a measured 9.43 ms gap. The corresponding two-click totals including the gap were 12.84 and 12.39 ms. A 24.65 ms gap increased total time to 25.78 ms. This behavior is consistent with frame timing. Keep the stability check and avoid adding fixed sleeps.

### Interaction and rendering checks

- [Click tests](../benchmarks/agent-loop/macos-flesh-races.json.gz) covered one successful control and ten interrupted gestures. There were no unintended writes or trailing clicks. The first click of an interrupted double-click committed once even though the receipt said zero completed actions. Never replay an ambiguous write.
- The [19 integration tests](test_flesh.py) passed, including three repetitions of the original held-Space focus change without a stray Pause click. A deliberate Space press still activated Pause once. These tests also cover cancellation, replacement, viewport changes, screenshots, CSSOM, canvas readback, observers and XMLHttpRequest.
- Across [100 separate page resets](../benchmarks/agent-loop/macos-flesh-longevity.json.gz) in one process, median physical footprint went from 138.36 MiB in the first ten visits to 141.05 MiB in the last ten. A longer run could behave differently.
- The [dynamic grid](../benchmarks/agent-loop/macos-flesh-grid.json.gz) returned all 2,432 expected values, including 320 nulls. Combined click and read calls won 32 of 56 matched transitions.
- The [checkout](../benchmarks/agent-loop/macos-flesh-checkout.json.gz) saved and read back River Bend. Its 960 × 600 screenshot differed at 5,158 RGB pixels (0.895%) from the [Linux Chromium reference](../evidence/checkout/0-0-chromium-6.png). Platform fonts and rendering can both contribute. Keep Chromium for visual and compatibility checks.

## First standalone measurements

The [archived compact prototype](../benchmarks/agent-loop/macos-flesh-compact-preview.json.gz) completed 100 independently verified saves plus four warmups in four processes. All 20 deliberately faulty cases were rejected. This was the earlier 39,280,290-byte development executable on Apple Silicon. Its source ID was `386ca92259bbaf873de7fbc831d45b22faaa40fae987fa73d7fe25d68f28093d`. The binary hash and complete timed MCP exchanges are in the recording. A current-source check should report a mismatch for this archive.

| Mode | Action p50 | Open + actions p50 | Open + actions p95 | Action calls | Median reply bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| step-full | 5.158 ms | 19.934 ms | 20.218 ms | 4 | 6,560 |
| step-delta | 4.849 ms | 19.845 ms | 20.013 ms | 4 | 1,148 |
| batch-delta | 4.977 ms | 19.923 ms | 20.085 ms | 1 | 362 |
| batch-none | 4.738 ms | 19.553 ms | 19.645 ms | 1 | 166 |
| batch-full | 4.695 ms | 19.831 ms | 20.078 ms | 1 | 1,651 |

For known steps use `batch-delta` with a separate record check. It used one call and 795 median bytes including requests, compared with four calls and 2,259 bytes for `step-delta`. It won only 7 of 20 paired visits on elapsed time. Use steps when an observation determines the next action. The unobserved batch still needed a separate audit.

In every mode the page displayed success on an incorrect write and a duplicate commit. Only the ledger caught those errors. Each post-save failure had one committed record and a four-action completed prefix. Each stale reference stopped before the replacement or trailing decoy could write. The experiment never replayed failed operations.

Median post-save RSS was 260.16 MiB in `batch-delta`, including no child processes. Median physical footprint was 238.61 MiB. The highest sampled lifetime peak across the four processes was 273.41 MiB. Launch to first verified save ranged from 107.29 to 745.37 ms. The warm table excludes launch. The [older two-process study](../benchmarks/agent-loop/README.md#flesh-with-a-separate-driver) had lower memory use. Its different driver, timers, engine release and observation encoding make the studies unsuitable for attributing a speed difference to the single executable.

This version used a per-process font index on disk and could activate a button on canceled Space input. It predates the keyboard, memory-only profile, viewport and text-read changes. To check the archive offline, run `python3 -B flesh/benchmark.py verify benchmarks/agent-loop/macos-flesh-compact-preview.json.gz` from the root.

## Use

Run `dist/flesh mcp --origin http://127.0.0.1:8000` as an MCP subprocess. Replace the origin with the numeric loopback address and port of your test server. Keep the executable path absolute in a client configuration. No installation, client registration or local listening socket is required by Flesh. The test app supplies its own HTTP server.

Flesh speaks line-delimited JSON-RPC. It handles [legacy initialization](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle) and [modern discovery](https://modelcontextprotocol.io/specification/2026-07-28/server/discover).

| MCP tool | When to use it |
| --- | --- |
| `flesh_step` | Navigate, interact, wait for assertions, optionally collect text and request a full or incremental observation. |
| `flesh_read` | Collect current DOM text without waiting or changing the last observation. |
| `flesh_screenshot` | Pass an empty object for a PNG of the configured viewport. The server writes no image files. |

The initial viewport is 1280 × 720 CSS pixels. Append `--viewport 390x844` for a narrow window or `--viewport 960x600` for the original checkout. Both dimensions must be 200 to 1920 and the area cannot exceed 2,073,600 pixels. The size survives resets. A small viewport tests responsive layouts with mouse input. It does not emulate a phone. Encoded PNGs over 4 MiB fail explicitly.

The following example opens the local form and verifies the selection before making any save request. Pass it as the arguments to `flesh_step`.

```json
{
  "reset": true,
  "observe": "full",
  "selectors": ["#state"],
  "actions": [
    {"op": "goto", "url": "http://127.0.0.1:8000/"},
    {"op": "click", "role": "button", "name": "Choose River Bend"},
    {"op": "expectText", "selector": "#state", "value": "Selected River Bend"}
  ]
}
```

The `selectors` field requests an ordered array of `texts` after the last successful action. For a separate read, call `flesh_read` with `{"selectors":["#state","output.notice"]}`. Missing nodes produce JSON null. An empty node produces an empty string. Each matched value is the node's exact `textContent`, which can include hidden descendants. A form's live value requires `expectValue`. Both text and images can contain sensitive or untrusted content.

Each read accepts 1 to 64 CSS selectors of up to 2,048 UTF-8 bytes each. Multiple matches, a text over 4,096 bytes or a combined read over 65,536 bytes fail the entire read. The error identifies the zero-based selector index. A batch validates selector syntax before dispatch. A read that fails after a click cannot undo it. Check the completed prefix and independently inspect any possible write.

- A batch runs up to 32 actions in order. Use `goto` with a URL on the configured origin. For other actions choose one CSS selector, a previously observed `ref`, or a `role` and exact `name` pair. Ambiguous targets fail. Names account for common labels, ARIA attributes and text. This is a subset of accessibility naming rules.
- `click`, `dblclick`, `hover`, `press` and `fill` wait for a visible, stable, enabled target and a clear hit test. They pin the resolved node until dispatch. `press` takes a key in `value`. `fill` takes plain text for a text control. The tool exposes no script evaluation, shell, uploads or arbitrary protocol calls.
- A control can be inside the viewport and still be clipped by a panel. When the control is offscreen or the hit test misses, Flesh uses Blood Browser's native scrolling, starting at the innermost container. It lets page callbacks run, compares fresh bounds across a completed frame and checks the hit point. Before dispatch, the original locator must resolve to the pinned node. This also applies to the initial target of `keySequence`. An already reachable control needs no scroll. No action gets replayed after dispatch.
- When a list reuses controls for different records, put the record key in the click selector, for example `[data-site="River Bend"]`. Flesh checks that it still matches exactly the pinned element and that the original hit still belongs to it as the click progresses. A reference or a generic selector can still identify the same node after its underlying record changes. A handler that has already run can have side effects even when the receipt says zero actions completed.
- `keySequence` focuses one target and sends up to 32 native key events. Each event has a `type` of `down` or `up` and a `key` from the tool schema. A second down repeats the key. Release all keys in the same sequence. The server rejects unbalanced sequences before starting the batch. A Space release can activate a control only if the initial down was allowed and the control retained focus.
- `expectVisible` and `expectHidden` check visibility. A missing selector counts as hidden. `expectFocused` checks keyboard focus. `expectText` compares whitespace-normalized DOM text and `expectValue` compares an ordinary text control's current value verbatim. Both take `value`. The input and assertion wait budget is three seconds per step. Page loads have a separate timeout.
- `reset` clears the page and network context. The process can retain the browser stylesheet and a verified index of macOS system fonts in memory. The network worker has no persistent profile. A navigation discards prior references. References follow a moved node while the JavaScript wrapper remains pinned. Removing the node and replacing it with a clone invalidates the original reference.
- `observe` defaults to `delta`. A new page, lost baseline or inefficient delta yields a full observation. Apply a delta only to the matching revision of the same document. Use `{"actions":[],"observe":"full"}` for a fresh read. `none` skips observation.
- The receipt reports `ok`, `completed` and, on success, `elapsedUs` and `observation`. A failed tool call returns `isError`. Invalid parameters are rejected before action dispatch. No batch is transactional. Stop after an error or lost response and check the system of record. **Never automatically replay an uncertain write.**
- Give each action request a fresh JSON-RPC ID. For a batch that can write, also supply a unique `operationId` string of 1 to 128 UTF-8 bytes. Flesh remembers both identifiers before dispatch, even if the action fails. Reusing either rejects the request. This history survives page resets and ends with the process. Once it reaches 32,768 identifiers or 2 MiB of key bytes, only observation and other read-only calls remain available. A new process or a backend that commits twice requires independent verification.

## Boundaries

Use disposable, trusted test pages. The engine runs in process without browser process isolation. Only one explicit HTTP origin is allowed. File loading is disabled. Page text is untrusted and may be sensitive. The engine processes events while handling calls, so this is unsuitable for background automation. The compact top-document snapshot covers common controls and headings. It can omit body text, labels, dialogs, shadow trees and frames. It caps observations at 100 entries, 10,000 scanned nodes and 160 UTF-8 bytes per label. A truncated snapshot is insufficient proof of success.

This is a new driver. It reuses the [Bloodwright change encoder](https://github.com/Thimorrow/bloodwright/blob/5a7401996aa0c129503b4e8a4cb1b6b0fb045f65/observations.blood) with a namespace change. Upstream [documents an embedded Playwright script](https://github.com/Thimorrow/bloodwright/blob/5a7401996aa0c129503b4e8a4cb1b6b0fb045f65/THIRD_PARTY.md). That script, its launcher, the reference browser and the upstream MCP server are excluded. The page's own JavaScript runs on Blood Browser. See [licensing](../THIRD_PARTY.md) and `dist/flesh --notices`.

## Engine profiles

All profiles compile Blood Browser into Flesh. The executable reports its engine version, source digest and profile with `--version`. The benchmark checks these before starting. The earlier two-process comparison used Blood Browser 0.1.10. Account for the [0.1.11 frame scheduler change](https://github.com/context-dot-dev/blood-browser/releases/tag/v0.1.11) and [0.1.12 changes](https://github.com/context-dot-dev/blood-browser/releases/tag/v0.1.12) when comparing runs.

The `grouped` profile preserves the full platform dispatch table and all internal stores. It groups 1,929 generated handlers into 171 functions across 25 binding modules. The `full` profile keeps the original generated functions too. Both use the same input adapter and memory-only network profile. API availability alone does not establish compatibility with other browsers.

The smaller `forms` profile keeps the engine's HTML, CSS layout, DOM, JavaScript, event handling, HTTP, cookies, storage and Fetch implementation. It changes only the staged dispatch table for optional JavaScript bindings. Calls to the disabled bindings raise a JavaScript error, so feature detection by name alone can be misleading. These groups cover animations, canvas, Web Crypto, CSSOM, device APIs, geometry, observers, performance, SVG, typed CSS, Web Audio, WebSockets, workers and XMLHttpRequest. Page rendering still uses the engine's layout and paint code. The `full` profile uses the original binding table.

The `compact` profile exposes the same bindings as `forms`. It omits 24 inactive internal object stores and groups 914 generated JavaScript handlers into 82 functions. Blood expands the types reachable from each handler's runtime parameter. Sharing that parameter across a group lowers compiler memory. The build preserves every active handler body and number, checks the generated mappings, and reconstructs the original source digest before any staged file is reused. This is a build optimization. It makes no guarantee about runtime speed.

## Reproduce locally

The native target is Apple Silicon macOS. Build tools include Python 3.11+, Apple command line tools and [Blood 0.0.21](https://github.com/anomalyco/blood/releases/tag/v0.0.21), matching the engine workspace. The Blood language is pre-alpha. Check memory, disk and the resource cost before compiling. From the repository root, run each command separately.

```sh
python3 -B flesh/build.py --prepare
python3 -B flesh/build.py --engine forms --test
python3 -B flesh/build.py --engine forms --check
python3 -B flesh/build.py --engine forms
python3 -B flesh/test_flesh.py -v
python3 -B flesh/benchmark.py run benchmarks/agent-loop/my-flesh.json.gz
python3 -B flesh/benchmark.py verify benchmarks/agent-loop/my-flesh.json.gz
```

Preparation is the only network step outside loopback. It downloads and verifies the pinned public archives and resolves Blood Browser's locked libraries. The compiler stays in `.venv/blood-sdk-0.0.21`. Source inputs, staged Blood files, package cache and compiler scratch stay under `build/flesh`. The build runs offline with the LLVM backend, one compiler job, optimization level 0 and no link-time optimization. Cold queries avoid a large incremental compiler cache.

Use `--engine grouped` to combine the full platform bindings with grouped handlers. Use `--engine compact` for the smaller compiler workload. Pass `--optimize` to the final build command for release mode at optimization level 2 with link-time optimization off. Even the reduced build can need several GiB of RAM just to check. To diagnose a component separately, pass a symbol such as `flesh.parse_rpc` after `--check`. A component check does not validate the entire engine. Preserve any existing executable and use a new evidence filename. The build and runner refuse to overwrite them.

The optional `--incremental` flag allows Blood to persist query results for subsequent builds. Budget more than 1 GB of extra disk for that cache. The configured 32 MiB cap covers decoded cache entries only. It does not limit total compiler memory.

### Optional compiler for constrained builds

The stock compiler checked the compact browser but exceeded the local memory budget when assembling the whole program. The [optional build helper](low_memory.py) uses a private Blood 0.0.21 compiler, library and database. The [patch](layout-pool.patch) interns repeated layout keys during decoding. It records each unit's ordered list of keys for dependency reads and preserves the first occurrence of each key in the final ordered union. It disables disk snapshots of this phase. The installed toolchain stays unchanged.

After regular preparation, use the following steps in place of the final stock compiler invocation. The first step downloads one more pinned source archive. All subsequent compiler steps run offline. The source, compiler, standard library and smoke test stay under `build/flesh/compiler-lab` and `build/flesh/compiler-tools`. The compiler uses the normal system allocator. Reserve several GiB of memory for the build and stop if system pressure rises.

```sh
python3 -B flesh/low_memory.py prepare
python3 -B flesh/low_memory.py compiler
python3 -B flesh/low_memory.py library
python3 -B flesh/low_memory.py compare
python3 -B flesh/low_memory.py build --engine compact
```

The comparison requires both compilers to produce the same output and identical executable bytes for a program with 90 nested generic record types and 180 functions. It records their hashes and the library identity before allowing the browser build. This checks one compiler workload. It does not prove equivalence on every program. Keep this compiler isolated from unrelated projects.

### Compiler memory experiment

The optional [disk-backed build helper](compiler_heap.py) links a [bounded C allocator](compiler/heap.c) into a separate copy of the compiler. It requires Apple Silicon with 16 KiB pages. Flesh itself is Blood. The browser's dependencies and imports are checked after linking. The installed SDK and the regular build path are unchanged.

To reproduce this experiment, complete the `low_memory.py` steps through `compare`, leave `dist/flesh` free and run these steps individually with normal memory pressure and sufficient disk and thermal headroom.

```sh
python3 -B flesh/compiler_heap.py probe
python3 -B flesh/compiler_heap.py compiler
python3 -B flesh/compiler_heap.py library
python3 -B flesh/compiler_heap.py compare
python3 -B flesh/compiler_heap.py verify
python3 -B flesh/compiler_heap.py build --tag release
```

The [allocator test](compiler/test.c) checks alignment, resize, zeroing, overflow, coalescing and concurrent use. The comparison builds the same proof program four times with backing off, on, on and off. The two 64 MiB trials reduced the compiler's reported peak physical footprint from 212.47 to 190.99 MiB. Sampled peak RSS increased from about 413 to 418 MiB. All four outputs matched the stock executable byte for byte. These measurements describe the compiler on a small program. File-backed pages still consume resources, and the pool falls back to system allocations.

The final command builds the grouped profile at optimization level 2 with one worker, no LTO and a 1 GiB private pool. The helper leaves scratch files under `build/flesh/compiler-tools/disk-trial/`. Treat `*.memory` as private compiler memory. Retire these files when their processes exit and the measurements have been recorded. Keep the receipts and inputs for verification. Use a fresh label for each build and preserve existing binaries.

When `dist/flesh` already holds a control, add `--candidate` to the build command. The result goes to `build/flesh/flesh-<tag>` without replacing the control. Check the binary, its embedded source identity and its linkage before selecting it as `dist/flesh`. The [five-app runner](../benchmarks/apps/machines.py) also pins the executable digest. The [scroll tests](test_scroll.py) require the grouped or full platform bindings and use only an isolated loopback fixture.

### Verify the experiment

The Python client serves the unmodified HTML from [fixture.mjs](../benchmarks/agent-loop/fixture.mjs), sends real MCP messages and independently records POST bodies, committed records and reads. It never executes Node. The [original comparison](../benchmarks/agent-loop/README.md) remains separate. Four new processes each perform a warmup followed by five rotations of all five modes. Each measured visit resets the context. Full, delta and no-observation batches send the same four actions as the two step modes. Twenty additional probes run in the first process.

Verification reconstructs observations offline, checks call boundaries, completion counts and all 124 distinct ledgers, and compares reconstructed state with fresh full reads. It never replays actions. Evidence includes the measured MCP requests and responses, per-call operation IDs, receipts, revision history, timing, process samples, input hashes and binary hash in gzip-compressed JSON. Medians and p95 use nearest ranks. Timings cover the client round trip and applying changes. Launch, independent audit reads and memory sampling are outside the action timer. Request and response bytes include the MCP envelope and newline.

Memory measurements exclude the external Python client and fixture. Post-save RSS is sampled with macOS `ps` for comparison with the older driver run. The harness also records the physical footprint and the lifetime peak from `proc_pid_rusage` for each process. The last sample is taken before exit. The first block includes the failure probes.

Use `python3 -B flesh/test_evidence.py benchmarks/agent-loop/my-flesh.json.gz` to check rejection of malformed evidence. It alters copies in memory and never opens a browser or repeats a write. The verifier also checks for duplicate JSON fields, nonfinite numbers and gaps in the expected sequence of request IDs within each process. It detects inconsistencies in the recorded experiment. It cannot authenticate an arbitrary third-party file.

### Additional workloads

The [workload runner](workloads.py) uses three fixtures without changing their source or the reference drivers. Run each workload once with a fresh output path. Use `verify` with a saved path to inspect results offline. Keep the upstream fixtures and the original checkout reference PNG in this repository.

```sh
python3 -B flesh/workloads.py grid grid.json.gz
python3 -B flesh/workloads.py longevity longevity.json.gz
python3 -B flesh/workloads.py races races.json.gz
python3 -B flesh/pacing.py run pacing.json.gz
.venv/bin/python -B flesh/workloads.py checkout checkout.json.gz
.venv/bin/python -B flesh/workloads.py verify checkout.json.gz
```

- The [counter](../benchmarks/driver-lab/fixture.html) only advances on trusted clicks. The harness checks shuffled keys and nulls against the lab's original request generator. It compares reading immediately at the end of a batch with issuing another MCP call. Both paths wait for the requested version. The delayed variant holds updates for 140 ms. Sessions alternate order across four seeds in one process. These are MCP timings on macOS, separate from the original Linux driver timings.
- The [assignment page](../benchmarks/assignment/dispatch.html) uses three identically named buttons. One process makes 100 visits with a page reset each time. Every visit checks the initial prompt, the selected site, the confirmed label and element identities. The assignment is in memory.
- The `races` workload adds a local write ledger and event handlers to a copy of that page in memory. It checks an ordinary click, a row rebound during six different events, duplication, an overlay, moving the row and a second click after the first committed. Verification checks the trigger, the resulting DOM, the completed prefix, any trailing click, submitted bodies and committed records. Each case has a fresh URL. Inspect any partial recording without replaying the failed action.
- The [pacing experiment](pacing.py) rotates five requested gaps between two assignment clicks across 50 fresh visits. It records the actual gap, both MCP requests and replies, and time from dispatch of the first click to return of the second. Opening is outside this timer. Use `python3 -B flesh/pacing.py verify pacing.json.gz` for offline verification.
- The [checkout](../agent_browser/example.html) requires trusted clicks and performs a real local save and readback. It uses the original Python example server, one 960 × 600 PNG and the repository's existing Pillow comparator. The saved file contains the image and result. Pixel counts are exact RGB differences against the recorded Linux Chromium image. Both platform fonts and browser rendering can affect this comparison.
