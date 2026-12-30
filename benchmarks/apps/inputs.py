"""Fetch immutable client-side test inputs before starting the offline loopback server."""
import base64
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
WEB = HERE / "web"

# Official npm dist.integrity values. No install, scripts, filesystem extraction or runtime CDN.
PACKAGES = {
    "scheduler": ("0.28.0", "juorfCmIkIw8tT+p5BXSm6PJjQF/ycEYmKyzURCIt/RaZIhL+PulbQ9Yu2z1HdOJDdqDTlxA1+xKBmHXJsczAw=="),
    "react": ("19.3.1", "QNhWdt7nrgVWWQG58QuGsAR3jv3Hbe4mb4vz7w2csnHavciZJgda1CPNaldF6eVxv90ud3jUXpKlHL69gO38yw=="),
    "react-dom": ("19.3.1", "Y0bARz53lhEC1NMCASs0/j+faB/zqt3R8hpvg1e8+61ZVJ4UL0UdC4cBbXfZMcIuhrfgeILTLe+ZeBCavQPtKQ=="),
    "vue": ("3.5.48", "gKZNTRN5XnjUZsCxzP8FmJPh2CjeyQhigwnmCFugna0DrXhPFm6MQJvq2VBaE5sFcargITTOkpExdhUXzn6SOQ=="),
    "codemirror": ("5.65.20", "i5dLDDxwkFCbhjvL2pNjShsojoL3XHyDwsGv1jqETUoW+lzpBKKqNTUWgQwVAOa0tUm4BwekT455ujafi8payA=="),
}
FILES = {
    "scheduler": ("cjs/scheduler.production.js",),
    "react": ("cjs/react.production.js",),
    "react-dom": ("cjs/react-dom.production.js", "cjs/react-dom-client.production.js"),
    "vue": ("dist/vue.runtime.global.prod.js",),
    "codemirror": ("lib/codemirror.js", "lib/codemirror.css"),
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def runtime_assets():
    selected = {}
    for name, (version, integrity) in PACKAGES.items():
        url = f"https://registry.npmjs.org/{name}/-/{name}-{version}.tgz"
        raw = subprocess.check_output(["curl", "-qfsS", "--max-time", "30", "--max-filesize", "4200000", url],
                                      timeout=35)
        if base64.b64encode(hashlib.sha512(raw).digest()).decode() != integrity:
            raise ValueError(f"Wrong digest for {name}")
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
            for part in FILES[name]:
                entry = archive.getmember("package/" + part)
                if not entry.isfile() or not 0 < entry.size < 2_000_000:
                    raise ValueError(part)
                selected[part.split("/")[-1]] = archive.extractfile(entry).read()
    # Load exactly the four production CommonJS modules in dependency order, unmodified.
    code = ["(function () { const modules = Object.create(null);"]
    for name, key in (("scheduler", "scheduler"), ("react", "react"), ("react-dom", "react-dom"),
                      ("react-dom-client", "react-dom/client")):
        body = selected[name + ".production.js"].decode()
        code.append(f"(function(exports, require){{\n{body}\n}})(modules['{key}'] = {{}}, key => modules[key]);")
    code.append("window.React = modules.react; window.ReactDOM = modules['react-dom/client']; })();")
    return {"react.js": "\n".join(code).encode(), "vue.js": selected["vue.runtime.global.prod.js"],
            "codemirror.js": selected["codemirror.js"], "codemirror.css": selected["codemirror.css"]}


def source_hashes():
    paths = [*HERE.glob("*.py"), *HERE.glob("*.mjs"), *WEB.iterdir(),
             ROOT / "flesh/client.py", ROOT / "flesh/fixture.py", ROOT / "benchmarks/agent-loop/package-lock.json"]
    return {str(p.relative_to(ROOT)): sha(p.read_bytes()) for p in sorted(paths)
            if p.is_file() and not p.name.startswith("test_")}


def encode(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
