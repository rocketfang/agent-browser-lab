# Assignment experiments

This page is a synthetic, in-memory choice. Confirmation changes a label. The separate checkout benchmark also verifies a server record.

The original evidence is in [evidence/assignment](../../evidence/assignment). For a fresh Linux run use Python 3.12 with the root reference dependencies, Pillow 13, Node.js 24 with the root dependencies installed, Bubblewrap and taskset. Set BLOOD_BIN and CHROMIUM_BIN to absolute executable paths outside /tmp. Run these commands from this directory in a fresh checkout with no old raw files.

```sh
bash isolated.sh trial.py
python3 score.py
bash isolated.sh clicks.py
bash isolated.sh recheck.py
mv raw/recheck.csv raw/recheck_first.csv
bash isolated.sh recheck.py
python3 audit.py
```

Each browser runs on one CPU with only loopback access, a temporary home and a fresh profile. The wrapper uses Linux user namespaces. Do not disable the Chromium sandbox to make a run pass.

* trial.py rotates four engine and driver setups through four blocks, with 24 measured visits per setup and task. It validates visit identity, site names, viewport, hit targets, both browser-generated clicks and the selected and confirmed names. PNG decoding is outside the timer. One captured pair per driver is retained.
* clicks.py adds Playwright mouse coordinates as a third method for both engines. The six separate challenges per method and engine deliberately move the intended row after its position was read. Six controls keep it still. The separate speed results are for stable rows.
* recheck.py repeats a fresh identity and hit check before the click. Moving the row right after this last check still causes a wrong selection in both browsers. The client detects the mismatch and withholds confirmation. That is a diagnostic, never a justification to repeat a write. Both runs of the recorded result used direct commands. The second removed an unused Playwright initializer after a shutdown warning on the first.
* score.py and audit.py recompute the two summaries. audit.py checks original outputs and the presence of all expected scenarios. The imposed timing of the row swap gives no estimate of its frequency on live sites.
