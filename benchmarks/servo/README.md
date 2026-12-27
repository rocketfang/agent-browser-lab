# Servo WebDriver comparison

Servo is a Rust browser engine. This standalone experiment uses the [official Linux Servo Tech Demo v0.9.0](https://github.com/servo/servo/releases/tag/v0.9.0). Its version command reported Servo 0.9.0-d3c09dcb1. We verified the release archive against the SHA-256 digest in GitHub release metadata. No browser binary is included.

## Results

All 72 timed visits passed. Each visited a fresh URL on the same local assignment page and checked the visit number, three site names, viewport size, output text and intended button's hit target. The 48 two-click visits verified the selected site and confirmation along with two trusted click events. Confirmation only changed a local label. Chromium and Blood measurements use a different automation protocol, so compare these as complete automation setups. The results cannot isolate the speed of the engine or the choice of programming language.

| Job | Measured tasks | Median ms | 95th percentile ms |
| --- | ---: | ---: | ---: |
| Read list and check target | 24 | 24.55 | 56.26 |
| Choose and confirm | 24 | 84.22 | 106.69 |
| Choose, confirm and return PNG | 24 | 117.36 | 138.54 |

The browser and local server shared one CPU on the Debian cloud host with software rendering and no external network. There were four fresh processes, three untimed warm-ups each and six measured visits per task per process. The clock starts before navigation and includes WebDriver, validation and optional screenshot transfer. It excludes process startup, session creation, and image validation. WebDriver requests opened individual local HTTP connections. Results are in [raw/servo.json](raw/servo.json).

In one [960 × 600 Servo screenshot](raw/servo.png), text rendered in a serif face where [Chromium](chromium-direct.png) showed sans serif. Playwright Core 1.62.1 flagged 4,930 of 576,000 pixels (0.856%). That missed both its default comparison and a 0.1% allowance. See [raw/compare.json](raw/compare.json). Only the saved River Bend pair was compared.

An independent keyboard case used the synthetic control panel. In all three fresh Servo runs, pressing Space on the surface, pressing Tab twice, repeating Space and releasing it left focus on Pause with zero clicks. The repeated keydown was trusted and canceled. This matched the Chromium result in this particular test. The [three event traces](raw/keys.json) do not establish general keyboard compatibility.

## Reproduce in a fresh copy

Use Debian x86-64 with Python 3.12, Pillow, Bubblewrap, taskset, and Servo's runtime libraries (including Mesa and GStreamer). The launcher needs permission to create isolated user and network namespaces. The browser can only connect to loopback. The raw directory is writable and repeated runs replace the files. Use a working copy to preserve the recorded evidence.

```sh
mkdir -p scratch raw
curl -fL https://github.com/servo/servo/releases/download/v0.9.0/servo-x86_64-linux-gnu.tar.gz -o servo.tar.gz
echo 'c4426acafa27794883e852bda70a68abf04e26dbe1ffe8d8099571bba3bac9ab  servo.tar.gz' | sha256sum --check
tar -xzf servo.tar.gz
bash isolated.sh servo_check.py
bash isolated.sh keys.py
```

Alternatively set SERVO_BIN to the absolute path of a verified servoshell executable. The optional screenshot comparison requires Node.js with playwright-core 1.62.1 available to the script.

```sh
echo '[{"name":"servo vs chromium","a":"chromium-direct.png","b":"raw/servo.png"}]' | node compare.cjs
```
