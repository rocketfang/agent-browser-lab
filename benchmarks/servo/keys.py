"""Check one native keyboard sequence through Servo WebDriver."""

import json
import os
import subprocess
from pathlib import Path

from servo_check import SERVO, api, isolated, prepare, session


def run():
    prepare()
    rows = []
    with isolated():
        os.environ.update(
            XDG_RUNTIME_DIR=os.environ["HOME"],
            LIBGL_ALWAYS_SOFTWARE="true",
            EGL_PLATFORM="surfaceless",
        )
        for i in range(3):
            with subprocess.Popen(
                [
                    SERVO,
                    "--headless",
                    "--webdriver=7832",
                    "--window-size=900x560",
                    "--temporary-storage",
                    "about:blank",
                ]
            ) as browser:
                try:
                    sid = session(browser)
                    api(sid + "/url", {"url": Path("panel.html").resolve().as_uri()})
                    api(
                        sid + "/execute/sync",
                        {"script": "window.prepare(false);return true;", "args": []},
                    )
                    pairs = (
                        [("keyDown", " ")]
                        + [("keyDown", "\ue004"), ("keyUp", "\ue004")] * 2
                        + [("keyDown", " "), ("keyUp", " ")]
                    )
                    steps = [{"type": kind, "value": value} for kind, value in pairs]
                    api(
                        sid + "/actions",
                        {"actions": [{"type": "key", "id": "keys", "actions": steps}]},
                    )
                    data = api(
                        sid + "/execute/sync",
                        {"script": "return window.snapshot();", "args": []},
                    )
                    rows.append(data)
                    print(
                        "Active",
                        data["active"],
                        "clicks",
                        data["clicks"],
                        "keys",
                        [
                            (
                                x.get("target"),
                                x.get("code"),
                                x.get("repeat"),
                                x.get("trusted"),
                                x.get("defaultPrevented"),
                            )
                            for x in data["trace"]
                            if x["type"] == "keydown"
                        ],
                        flush=True,
                    )
                    api(sid, method="DELETE")
                finally:
                    if browser.poll() is None:
                        browser.kill()
    Path("raw/keys.json").write_text(json.dumps(rows, indent=2) + "\n")


if __name__ == "__main__":
    run()
