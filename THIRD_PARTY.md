# Licenses and provenance

The MIT license in this repository applies to the original lab code, synthetic examples and reports. This tree contains no upstream browser, language compiler, Playwright source tree or prebuilt executable. Test images show the lab’s own fixtures. An upstream project's license still applies to its code and distribution. Refer to the exact version's notices when packaging or adapting it.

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
