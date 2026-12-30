"""Build a standalone Flesh for Apple Silicon. Python is a build tool only."""
import argparse
import hashlib
import io
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tarfile
import urllib.request

import arenas
import bindings

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
WORK = ROOT / "build/flesh"
BROWSER = WORK / "browser"
DRIVER = WORK / "driver"
SDK = ROOT / ".venv/blood-sdk-0.0.21"
OUTPUT = ROOT / "dist/flesh"
TABLE = Path("pkg/engine/web/gen_table.blood")
IO = Path("pkg/netio/io.blood")
FONT_LOADER = Path("pkg/engine/web/loader_fonts.blood")
INPUT_PAGE = Path("pkg/engine/web/input_page.blood")
INPUT_MOUSE = Path("pkg/engine/web/input_mouse.blood")
PROFILES = ("full", "forms", "compact", "grouped")
DISPATCHERS = {TABLE.with_name(f"gen_{name}.blood"): name for name in bindings.AREAS}
# The forms profile keeps the same page, JS interpreter, DOM, layout, user
# input, fetch and cookies. Optional JS bindings throw instead of returning
# dummy values. Preserve module numbers so no ID can call a different API.
OMITTED = tuple(bindings.OPTIONAL)
BROWSER_VERSION = "0.1.12"
BROWSER_REV = "a14972a33970b607dfe22ae0657918fe6bc9c643"
DRIVER_REV = "5a7401996aa0c129503b4e8a4cb1b6b0fb045f65"
# A compressed digest checks the downloaded bytes. The tree digest also
# verifies every existing file before reusing a local source or toolchain.
INPUTS = (
    (BROWSER, f"https://codeload.github.com/context-dot-dev/blood-browser/tar.gz/{BROWSER_REV}",
     "1aea3a07ee2d95ef5e83ea8ffa7bc0ca64c96b98322d036dfe2c55acd2d84452",
     "a0808136fa94ff360f6b675e5243f5310339bfb2b105f3627252809a43fe4421"),
    (DRIVER, f"https://codeload.github.com/Thimorrow/bloodwright/tar.gz/{DRIVER_REV}",
     "ce706029606b49800944a3044ffb4437c626c10c692c88e25c0603a8f6a010ec",
     "6dcf42a2b5abc48e1ee9b79a33a05502253de3e476a73c08fecd731e7201a1b5"),
    (SDK, "https://github.com/anomalyco/blood/releases/download/v0.0.21/blood-0.0.21-macos-arm64.tar.gz",
     "6e9ab48ee402bbec2d22ac5fcf414ab01d2fe5faec5a52c6204df1d299245f5a",
     "0fd2d306f1a6c6d750f758a808e0fe99d03e858e0eb6488d6a6b35c857a2d78c"),
)


def check(condition, message):
    if not condition:
        raise SystemExit(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def table_sources():
    path = BROWSER / TABLE
    staged = path.read_bytes()
    full = arenas.original(staged)
    edits = []
    for name in OMITTED:
        dispatch = b"web.gen.call_" + name.encode() + b" }"
        limited = b"flesh_unavailable } // Flesh forms, replaces " + dispatch
        full = full.replace(limited, dispatch)
        edits.append((dispatch, limited))
    forms = full
    for dispatch, limited in edits:
        check(forms.count(dispatch) == 1, "Unexpected native dispatch table")
        forms = forms.replace(dispatch, limited)
    sources = {"full": full, "grouped": full, "forms": forms, "compact": arenas.prune(forms)}
    check(staged in sources.values(), "Unrecognized staged engine edits")
    return sources


def io_sources():
    # Keep the user's profile out of the network worker, including the
    # installed fonts index. The same policy applies on each page reset.
    staged = (BROWSER / IO).read_bytes()
    original = b"    let settings = host_paths(config)\n"
    isolated = original + b'    settings.profile_dir = "" // Flesh uses a memory-only profile.\n'
    raw = staged.replace(isolated, original)
    check(raw.count(original) == 1, "Unexpected network worker setup")
    changed = raw.replace(original, isolated)
    check(staged in (raw, changed), "Unexpected network worker edits")
    return raw, changed


def font_sources():
    # The engine sends file data over an unbounded channel. With hundreds of
    # installed faces the I/O thread can outrun indexing by hundreds of MiB.
    # Limit only the initial index queue. Keep the path order, sample size,
    # full-file fallback, deadline and selected-face reads intact.
    begin = b"    for i in 0..h.font.files.len() {\n        if !h.db.has_file(h.font.files[i].path) {"
    finish = b"        if h.font.reading == 0 && h.font.phase is .Indexing { save_fonts(mut h) }"
    last = b"    if h.font.reading == 0 { finish_font_scan(mut h) }\n}\n\n/// Every file is indexed"
    edits = [
        (b"    pub reading: u32 = 0\n", b"    pub reading: u32 = 0\n    priv flesh_cursor: u64 = 0\n"),
        (last, b"}\n\n/// Every file is indexed"),
        (begin, b"""    h.font.flesh_cursor = 0
    flesh_index_more(mut h)
    if h.font.reading == 0 { finish_font_scan(mut h) }
}

priv fn flesh_index_more(mut h: Host) {
    while h.font.reading < 4 && h.font.flesh_cursor < h.font.files.len() {
        let i = h.font.flesh_cursor
        h.font.flesh_cursor += 1
        if !h.db.has_file(h.font.files[i].path) {"""),
        (finish, b"""        if h.font.phase is .Indexing {
            flesh_index_more(mut h)
            if h.font.reading == 0 { save_fonts(mut h) }
        }"""),
    ]
    return reversible(FONT_LOADER, edits, b"priv fn flesh_index_more(")


def reversible(path, edits, marker):
    """Recover the exact vendored input, then allow only the expected transformation."""
    staged = (BROWSER / path).read_bytes()
    raw = staged
    if marker in staged:
        for before, after in reversed(edits):
            check(raw.count(after) == 1, f"Unrecognized staging in {path}")
            raw = raw.replace(after, before)
    changed = raw
    for before, after in edits:
        check(changed.count(before) == 1, f"Unexpected engine input in {path}")
        changed = changed.replace(before, after)
    check(staged in (raw, changed), f"Unexpected staged changes in {path}")
    return raw, changed


def pointer_sources(path):
    # The upstream double-click uses a new hit for click two. Here the
    # requested identity must own the point throughout the entire gesture.
    if path == INPUT_PAGE:
        branch = b"""            input_move(mut rt, a.node, a.at)
            input_click(mut rt, a.node, 1)
            if a.kind is .Double {
                let to = pointer_hit(mut rt.host, a.at.x, a.at.y)
                if to.is_some() { input_click(mut rt, to, 2) }
            }"""
        target = b"pub struct InputAction {\n"
        owner = target + b"    pub flesh_owner: base.NodeId = base.NO_NODE\n"
        pinned = b"            return flesh_pointer_click(mut rt, a.node, a.flesh_owner, a.at, a.text, a.kind is .Double)"
        return reversible(path, [(target, owner), (branch, pinned)], b"return flesh_pointer_click(")
    check(path == INPUT_MOUSE, "Unexpected pointer module")
    # Low-level drag and pointer event paths keep the original signatures
    # and semantics. Whole clicks also recheck the original record selector
    # between DOM events, before dispatching any subsequent click.
    down = b"priv fn input_down(mut rt: js.Runtime, node: base.NodeId, count: i32) -> (bool, bool, bool) {"
    down_guard = down + b"""
    flesh_down(mut rt, node, count, FleshGuard {})
}

priv fn flesh_down(mut rt: js.Runtime, node: base.NodeId, count: i32, guard: FleshGuard) -> (bool, bool, bool) {"""
    up = b"priv fn input_up(mut rt: js.Runtime, pressed: base.NodeId, node: base.NodeId, count: i32, compat: bool) {"
    up_guard = up + b"""
    let _ = flesh_up(mut rt, pressed, node, count, compat, FleshGuard {})
}

priv fn flesh_up(mut rt: js.Runtime, pressed: base.NodeId, node: base.NodeId, count: i32, compat: bool, guard: FleshGuard) -> bool {"""
    on_down = b'    let compat = mouse_notify(mut rt, node, "pointerdown", 0, base.NO_NODE)'
    on_mouse = b'    let go = enabled && compat && mouse_notify(mut rt, node, "mousedown", count, base.NO_NODE)'
    verify_down = b"\n    if !flesh_contact(mut rt.host, node, guard) { return (false, false, false) }"
    on_up = b'    let _ = mouse_notify(mut rt, n, "pointerup", 0, base.NO_NODE)'
    verify_up = b"""    if guard.owner.is_some() && (n != node || !flesh_contact(mut rt.host, node, guard)) {
        rt.host.events.input.captured = base.NO_NODE
        return false
    }
""" + on_up + b"""
    if !flesh_contact(mut rt.host, node, guard) {
        rt.host.events.input.captured = base.NO_NODE
        return false
    }"""
    release = b'    if cap.is_some() { let _ = mouse_notify(mut rt, cap, "lostpointercapture", 0, base.NO_NODE) }'
    signature = b"priv fn input_click(mut rt: js.Runtime, node: base.NodeId, count: i32) {"
    start = b"""priv fn input_click(mut rt: js.Runtime, node: base.NodeId, guard: FleshGuard, count: i32) -> bool {
    if !flesh_contact(mut rt.host, node, guard) { return false }"""
    stale = b"    if node.is_none() || !connected(rt.host.doc, node) || click_disabled(rt.host.doc, node) { return }"
    checked = (b"    if !flesh_contact(mut rt.host, node, guard) || "
               b"click_disabled(rt.host.doc, node) { return false }")
    end = b'    if count == 2 { let _ = mouse_notify(mut rt, node, "dblclick", 2, base.NO_NODE) }'
    tail = b"""    if count == 2 {
        if !flesh_contact(mut rt.host, node, guard) { return false }
        let _ = mouse_notify(mut rt, node, "dblclick", 2, base.NO_NODE)
    }
    true"""
    edits = [
        (down, down_guard), (up, up_guard), (on_down, on_down + verify_down), (on_mouse, on_mouse + verify_down),
        (on_up, verify_up), (release, release + b"\n    true"), (signature, start),
        (b"= input_down(mut rt, node, count)", b"= flesh_down(mut rt, node, count, guard)"),
        (b"    input_up(mut rt, node, node, count, compat)",
         b"    if !flesh_up(mut rt, node, node, count, compat, guard) { return false }"),
        (stale, checked), (end, tail),
    ]
    return reversible(path, edits, b"priv fn flesh_down(")


def dispatcher_sources(relative):
    staged = (BROWSER / relative).read_bytes()
    original = bindings.original(staged)
    grouped = bindings.grouped(DISPATCHERS[relative], original)
    check(staged in (original, grouped), f"Unexpected staged handler edits in {relative}")
    return original, grouped


def tree_id(root):
    digest = hashlib.sha256()
    names = []
    for path in root.rglob("*"):
        relative = path.relative_to(root)
        if root == BROWSER and relative.parts[0] == ".blood":
            continue
        check(not path.is_symlink(), f"Unexpected symlink {path}")
        name = relative.as_posix()
        if root == BROWSER and (name.startswith("pkg/flesh/") or name == "pkg/engine/web/flesh_input.blood"):
            continue
        if path.is_file():
            names.append(name)
    for name in sorted(names):
        # Always verify the exact original input, including when resuming a
        # previously staged forms build. Reject any other transformation.
        if root == BROWSER and name == TABLE.as_posix():
            hashed = hashlib.sha256(table_sources()["full"]).digest()
        elif root == BROWSER and name == IO.as_posix():
            hashed = hashlib.sha256(io_sources()[0]).digest()
        elif root == BROWSER and name == FONT_LOADER.as_posix():
            hashed = hashlib.sha256(font_sources()[0]).digest()
        elif root == BROWSER and Path(name) in (INPUT_PAGE, INPUT_MOUSE):
            hashed = hashlib.sha256(pointer_sources(Path(name))[0]).digest()
        elif root == BROWSER and Path(name) in DISPATCHERS:
            hashed = hashlib.sha256(dispatcher_sources(Path(name))[0]).digest()
        else:
            hashed = bytes.fromhex(sha(root / name))
        digest.update(name.encode() + b"\0" + hashed)
    return digest.hexdigest()


def fetch(path, url, expected):
    with urllib.request.urlopen(url, timeout=120) as response:
        archive = response.read(150_000_001)
    check(hashlib.sha256(archive).hexdigest() == expected, f"Unexpected archive for {path.name}")
    with tarfile.open(fileobj=io.BytesIO(archive)) as contents:
        check(sum(item.size for item in contents) < 300_000_000, "Archive too large")
        path.mkdir(parents=True, exist_ok=False)
        for item in contents:
            if item.isdir():
                continue
            parts = Path(item.name).parts
            check(item.isfile() and not Path(item.name).is_absolute() and ".." not in parts, "Unsafe member")
            output = path.joinpath(*(parts if path == SDK else parts[1:]))
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open("xb") as stream:
                shutil.copyfileobj(contents.extractfile(item), stream)
            if path == SDK and item.mode & 0o111:
                output.chmod(0o755)


def write_generated(table, selected):
    if table.read_bytes() != selected:
        pending = WORK / "pending-table"
        with pending.open("xb") as stream:
            stream.write(selected)
        pending.replace(table)


def stage(profile):
    files = {path.name: path.read_text() for path in (HERE / "src").glob("*.blood")}
    write_generated(BROWSER / TABLE, table_sources()[profile])
    write_generated(BROWSER / IO, io_sources()[1])
    write_generated(BROWSER / FONT_LOADER, font_sources()[1])
    for relative in (INPUT_PAGE, INPUT_MOUSE):
        write_generated(BROWSER / relative, pointer_sources(relative)[1])
    grouped = bindings.AREAS if profile == "grouped" else bindings.CORE if profile == "compact" else {}
    for relative, area in DISPATCHERS.items():
        orig, groups = dispatcher_sources(relative)
        write_generated(BROWSER / relative, groups if area in grouped else orig)
    files["profile.blood"] = (f'namespace flesh\n\npriv const PROFILE: str = "{profile}"\n'
                              f'priv const ENGINE_VERSION: str = "{BROWSER_VERSION}"\n'
                              f'priv const SOURCE_ID: str = "{source_id()}"\n')
    notices = [
        "Flesh 0.1.0\n", (ROOT / "LICENSE").read_text(),
        f"Blood Browser v{BROWSER_VERSION}, {BROWSER_REV}. Flesh adds a native input adapter.",
        "Flesh disables disk profiles in pkg/netio/io.blood.",
        "Flesh limits outstanding font index requests in pkg/engine/web/loader_fonts.blood.",
        "Flesh rechecks click targets in pkg/engine/web/input_page.blood and input_mouse.blood.",
        (f"Flesh {profile} modifies web/gen_table.blood to disable " + ", ".join(OMITTED)
         if profile in ("forms", "compact") else "Full platform dispatch table."),
        ("Flesh groups generated handlers for " + ", ".join(grouped) if grouped else ""),
        ("Flesh omits unused arena definitions for " + ", ".join(sorted(arenas.INACTIVE))
         if profile == "compact" else ""),
        *(BROWSER.joinpath(path).read_text() for path in (
            "LICENSE", "THIRD-PARTY.md", "UNICODE-LICENSE.txt", "pkg/fonts/OFL.txt",
            "pkg/avif/NOTICE", "pkg/webcrypto/LICENSE", "packaging/blood-notices.md")),
        "Blood 0.0.21", (SDK / "LICENSE").read_text(),
        f"Bloodwright, {DRIVER_REV}. Only observations.blood, namespace changed.",
        (DRIVER / "NOTICE").read_text(), (DRIVER / "LICENSE").read_text(),
    ]
    text = "\n\n".join(notices)
    check('"##' not in text, "Notice delimiter collision")
    files["notices.blood"] = 'namespace flesh\n\npriv const NOTICES: str = r##"' + text + '\n"##\n'
    # Only the change encoder. Exclude the upstream driver, browser launcher,
    # MCP server and injected Playwright DOM helper from the entire workspace.
    changes = (DRIVER / "observations.blood").read_text()
    check(changes.startswith("namespace playwright\n"), "Unexpected observation module")
    files["observations.blood"] = (
        "// Adapted for Flesh from Thimorrow/Bloodwright, Apache-2.0. Namespace changed.\n"
        + changes.replace("namespace playwright", "namespace flesh", 1))
    target = BROWSER / "pkg/flesh"
    target.mkdir(exist_ok=True)
    check(not any(p.name not in files for p in target.iterdir()), "Unexpected staged source")
    for name, content in files.items():
        (target / name).write_text(content)
    shutil.copyfile(HERE / "engine/flesh_input.blood", BROWSER / "pkg/engine/web/flesh_input.blood")
    # Select only Flesh and its transitive engine packages. Do not change
    # either upstream manifest. Keep the canonical hashes of the locked deps.
    # print is referenced by an upstream engine test during symbol discovery.
    members = ("avif base css dom engine flesh fonts html layout net netio paint print raster "
               "tls12 unorm vp8 webcrypto webgl").split()
    manifest = (BROWSER / "workspace.blood").read_text()
    names = "\n".join(f'        "browser/pkg/{name}"' for name in members)
    manifest = manifest[:manifest.index("members:")] + f"members: [\n{names}\n    ]\n    " + manifest[manifest.index("toolchain:"):]
    lock = (BROWSER / "package.lock").read_text()
    lock = re.sub(r'    LockedDep \{\n      name: "(?:ansi|md|regex)"\n.*?\n    \}\n', "", lock, flags=re.S)
    check(lock.count("LockedDep {") == 8, "Unexpected engine dependency set")
    for name, text in (("workspace.blood", manifest), ("package.lock", lock)):
        path = WORK / name
        if path.exists():
            check(path.read_text() == text and not path.is_symlink(), f"Changed manifest {path}")
        else:
            with path.open("x") as stream:
                stream.write(text)


def source_id():
    digest = hashlib.sha256()
    for path in sorted([*HERE.glob("src/*.blood"), *HERE.glob("engine/*.blood"),
                        HERE / "arenas.py", HERE / "bindings.py", HERE / "build.py", ROOT / "LICENSE"]):
        digest.update(path.relative_to(ROOT).as_posix().encode() + b"\0" + bytes.fromhex(sha(path)))
    return digest.hexdigest()


def build_flags(optimize):
    return ["--release" if optimize else "--dev", "--opt", "2" if optimize else "0", "--lto", "off"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=PROFILES, default="full",
                        help="use the complete or reduced JavaScript binding set")
    parser.add_argument("--optimize", action="store_true", help="emit a release build at -O2 without LTO")
    parser.add_argument("--incremental", action="store_true",
                        help="allow the compiler's local on-disk query cache for resumed builds")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--prepare", action="store_true", help="download the pinned compiler and inputs, then exit")
    action.add_argument("--test", action="store_true", help="run the independent native protocol and delta tests")
    action.add_argument("--check", nargs="*", metavar="ENTRY",
                        help="check the native entry point or symbols one at a time without emitting code")
    args = parser.parse_args()
    check(platform.system() == "Darwin" and platform.machine() == "arm64", "Requires Apple Silicon macOS")
    for path, url, archive_hash, tree_hash in INPUTS:
        check(path.resolve() == path, f"Unexpected input location {path}")
        if not path.exists() and args.prepare:
            fetch(path, url, archive_hash)
        check(path.is_dir() and tree_id(path) == tree_hash, f"Missing or changed {path}. Prepare verified inputs first.")
    # A one-off build should not persist a gigabyte-scale per-symbol query
    # cache. Cold mode still uses the verified toolchain and locked packages.
    env = dict(os.environ, BLOOD_PKG_CACHE=str(WORK / "pkgs"), BLOOD_CACHE_DIR=str(WORK / "cache"),
               BLOOD_TOOLCHAIN_AUTO="0", BLOOD_TOOLCHAIN="local", BLOOD_JOBS="1", BLOOD_THREADS="1",
               BLOOD_QUERY_V2_COLD="0" if args.incremental else "1", BLOOD_QUERY_CACHE_MB="32",
               BLOOD_OBJ_CACHE="0", BLOOD_DEV_BACKEND="llvm",
               MallocSpaceEfficient="1", MallocAggressiveMadvise="1",
               BLOOD_DAEMON="0", BLOOD_OFFLINE="0" if args.prepare else "1",
               GIT_TERMINAL_PROMPT="0")
    compiler = SDK / "blood"
    if args.prepare:
        subprocess.run([compiler, "pkg", "fetch"], cwd=BROWSER, env=env, check=True)
        return
    check(args.test or args.check is not None or not (OUTPUT.exists() or OUTPUT.is_symlink()), f"Preserve existing {OUTPUT} before rebuilding")
    stage(args.engine)
    OUTPUT.parent.mkdir(exist_ok=True)
    env["TMPDIR"] = str(WORK / "tmp")
    Path(env["TMPDIR"]).mkdir(exist_ok=True)
    if args.test:
        result = subprocess.run([compiler, "test", "browser/pkg/flesh/protocol_tests.blood",
                                 "browser/pkg/flesh/observations.blood", "--engine", "native",
                                 "--dev", "--self-profile", "--no-color"], cwd=WORK, env=env)
        raise SystemExit(result.returncode)
    if args.check is not None:
        for symbol in args.check or ["flesh.main"]:
            print("Checking", symbol, flush=True)
            result = subprocess.run([compiler, "check", symbol, "--self-profile", "--all-errors", "--no-color"],
                                    cwd=WORK, env=env)
            if result.returncode:
                raise SystemExit(result.returncode)
        return
    result = subprocess.run([compiler, "build", "flesh.main", *build_flags(args.optimize),
                             "--self-profile", "--all-errors", "--no-color", "-o", OUTPUT], cwd=WORK, env=env)
    if result.returncode:
        raise SystemExit(result.returncode)
    print("Flesh source", source_id(), "executable", sha(OUTPUT))


if __name__ == "__main__":
    main()
