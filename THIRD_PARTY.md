# Licenses and provenance

The MIT license in this repository applies to the original lab code, synthetic examples and reports. The repository includes a small build-time compiler patch. Browser, compiler and Playwright source trees and prebuilt executables remain external. Test images show the lab’s own fixtures. An upstream project's license still applies to its code and distribution. Refer to the exact version's notices when packaging or adapting it.

| Upstream | Top-level terms | How this lab uses it |
| --- | --- | --- |
| [Blood Browser](https://github.com/context-dot-dev/blood-browser/blob/v0.1.3/LICENSE) | MIT | External local executable. Keep the upstream copyright and permission notice with copies or substantial extracts. |
| [Chromium](https://github.com/chromium/chromium/blob/main/LICENSE) | BSD-style, plus other component licenses | External local executable. Check third-party notices before redistribution. |
| [Playwright](https://github.com/microsoft/playwright/blob/main/LICENSE) | Apache-2.0 | Optional Python and Node dependencies. Retain the license, required notices and mark modifications if distributing covered changes. |
| [Servo](https://github.com/servo/servo/blob/main/LICENSE) | MPL-2.0 with dependency-specific licenses | External executable via WebDriver. Review file-level source and notice obligations if distributing modifications. |
| [Rattle](https://github.com/anthropics/rattle/blob/main/LICENSE) | Apache-2.0 | Feasibility study and original test vectors only. |

Runtime dependencies include [Pillow](https://github.com/python-pillow/Pillow/blob/main/LICENSE), [websockets](https://github.com/python-websockets/websockets/blob/main/LICENSE) and, for the C++ experiment, [json-c](https://github.com/json-c/json-c/blob/master/COPYING). Their licenses apply independently. No compiler or engine performance is inferred from its license or implementation language.

## Agent loop study

[Bloodwright 0.1.1](https://www.npmjs.com/package/bloodwright/v/0.1.1) and [Playwright Core 1.66.1](https://www.npmjs.com/package/playwright-core/v/1.66.1) are external Apache-2.0 dependencies used only by the optional experiment. The upstream [license](https://github.com/Thimorrow/bloodwright/blob/main/LICENSE) and [notices](https://github.com/Thimorrow/bloodwright/blob/main/NOTICE) accompany the package. No native driver or browser is vendored.

The [runner samples](benchmarks/agent-loop/runner-samples.json) are selected numeric measurements from [Thimorrow's published data](https://github.com/Thimorrow/bloodwright/blob/5a7401996aa0c129503b4e8a4cb1b6b0fb045f65/evidence/runner.json). We paired the rows and retained only the run index, order, durations and peak process-tree memory. This is a reanalysis of external measurements. The linked project retains its own terms.

## Browser libraries in the five-app study

The [test input loader](benchmarks/apps/inputs.py) verifies the npm archive digests for [React 19.3.1](https://www.npmjs.com/package/react/v/19.3.1), [React DOM 19.3.1](https://www.npmjs.com/package/react-dom/v/19.3.1), [Scheduler 0.28.0](https://www.npmjs.com/package/scheduler/v/0.28.0), [Vue 3.5.48](https://www.npmjs.com/package/vue/v/3.5.48) and [CodeMirror 5.65.20](https://www.npmjs.com/package/codemirror/v/5.65.20). These MIT-licensed packages are fetched into memory for a live comparison. The test server serves selected production files locally. No package code is included in the executable or the recorded results.

## Native Flesh

[Flesh](flesh/README.md) builds from pinned external inputs. The local executable embeds the license and notice texts, available with `--notices`. Keep them with any copies. No upstream binary or source archive is checked in.

- [Blood Browser v0.1.12](https://github.com/context-dot-dev/blood-browser/tree/a14972a33970b607dfe22ae0657918fe6bc9c643) supplies the engine and networking. Flesh adds an input adapter to the engine namespace and disables the persistent profile in the staged `pkg/netio/io.blood`. It also limits pending index requests in `pkg/engine/web/loader_fonts.blood` to four and rechecks click identity in `pkg/engine/web/input_page.blood` and `pkg/engine/web/input_mouse.blood`. The optional [forms and compact profiles](flesh/README.md#engine-profiles) disable selected JavaScript bindings in the staged `web/gen_table.blood`. The compact profile also omits inactive object stores and groups the generated functions in eleven `web/gen_*.blood` files. The grouped profile keeps all platform APIs and groups generated functions in 25 such files. The browser's [third-party terms](https://github.com/context-dot-dev/blood-browser/blob/v0.1.12/THIRD-PARTY.md) apply, including the [unmodified public suffix data](https://github.com/context-dot-dev/blood-browser/blob/v0.1.12/pkg/net/suffixes.blood).
- [Blood v0.0.21](https://github.com/anomalyco/blood/tree/v0.0.21) supplies the toolchain, standard library and locked packages under its [license](https://github.com/anomalyco/blood/blob/v0.0.21/LICENSE) and [third-party notices](https://github.com/anomalyco/blood/blob/v0.0.21/THIRD-PARTY-NOTICES.md).
- The optional [compiler patch](flesh/layout-pool.patch) includes an MIT notice for the modified [query](https://github.com/anomalyco/blood/blob/37743b769c9addf5c6ed0357caede6d6e8979992/compiler/query/close.blood) and [session](https://github.com/anomalyco/blood/blob/37743b769c9addf5c6ed0357caede6d6e8979992/compiler/query/session/close.blood) sources. The local compiler shares repeated layout descriptions during a single build. Flesh runs without the compiler.
- The [compiler memory experiment](flesh/compiler_heap.py) stages a compiler-only FFI declaration and links the project's [C allocator](flesh/compiler/heap.c) into a private build of Blood. The Flesh executable has no dependency on this allocator.
- [Bloodwright observations.blood](https://github.com/Thimorrow/bloodwright/blob/5a7401996aa0c129503b4e8a4cb1b6b0fb045f65/observations.blood) supplies the change encoder. The generated file marks the namespace change. The [Apache 2.0 license](https://github.com/Thimorrow/bloodwright/blob/5a7401996aa0c129503b4e8a4cb1b6b0fb045f65/LICENSE) and [upstream notice](https://github.com/Thimorrow/bloodwright/blob/5a7401996aa0c129503b4e8a4cb1b6b0fb045f65/NOTICE) are retained. References to Microsoft Playwright in those notices are attribution.
