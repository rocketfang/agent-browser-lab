"""Launch guard. No browser can run through the demo command without this check."""

import os
import socket
import tempfile
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def prepare():
    if len(os.sched_getaffinity(0)) != 1 or {
        name for _, name in socket.if_nameindex()
    } != {"lo"}:
        raise RuntimeError(
            "one CPU and a disconnected private loopback network required"
        )
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))


@contextmanager
def isolated():
    with tempfile.TemporaryDirectory(dir=ROOT / "scratch") as tmp:
        env = os.environ.copy()
        try:
            os.environ.update(
                HOME=tmp, XDG_CACHE_HOME=tmp, XDG_CONFIG_HOME=tmp, TMPDIR=tmp
            )
            for k in tuple(os.environ):
                if k.upper().endswith("_PROXY") or k in (
                    "DBUS_SESSION_BUS_ADDRESS",
                    "DISPLAY",
                    "WAYLAND_DISPLAY",
                    "XDG_RUNTIME_DIR",
                ):
                    os.environ.pop(k, None)
            yield
        finally:
            os.environ.clear()
            os.environ.update(env)
