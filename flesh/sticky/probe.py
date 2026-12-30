"""One offline Blood layout comparison. Pass an unused directory directly under /private/tmp.
table.patch targets the pinned Flesh builder. Apply only in isolation, as done here.
It is deliberately inactive in the verified 120/120 browser. A future full build
needs a distinct source identity, a new executable and end-to-end verification.
The caller owns heat/memory supervision and retirement of that private scratch directory.
The real browser, staged engine, build script, archived run and package caches stay read-only.
"""
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import build
from build import BROWSER, SDK, check, sha
from low_memory import environment


def candidate(work):
    # Only the temporary copy receives the opt-in build patch.
    file = HERE.parent / "build.py"
    patch = HERE / "table.patch"
    check(sha(file) == "a564700a47cbbb33f435933d88ff1ef3bc34c834be4ea0a6b35f8dde51680a6a", "Unexpected builder")
    check(sha(patch) == "374c82a77d37fc9b4c13a2a3471b4ef5c32797636fbbc79b9a0c1ebde7d3d5fa", "Unexpected patch")
    dest = work / "flesh/build.py"
    dest.parent.mkdir()
    dest.write_bytes(file.read_bytes())
    subprocess.run(["/usr/bin/patch", "-s", "-f", "-p1", "-F", "0", "-i", patch, "flesh/build.py"],
                   cwd=work, check=True, timeout=5)
    check(sha(dest) == "f140c34a4a2fd31416d6cc362553729c2f5daf99b92f1562612b2950ce92c8ff", "Unexpected candidate builder")
    ns = runpy.run_path(str(dest))
    src = BROWSER / ns["LAYOUT_TREE"]
    check(sha(src) == "422c36aa6fd801fe5fcf0166fae961e67ef3a188db19ed2d2a7aca8c96951d00", "Unexpected engine")
    staged = ns["BROWSER"] / ns["LAYOUT_TREE"]
    check(work in staged.resolve().parents, "Stage must be private")
    staged.parent.mkdir(parents=True)
    staged.write_bytes(src.read_bytes())
    before, after = ns["sticky_sources"]()
    check(before == src.read_bytes() and after != before, "Missing change")
    ns["write_generated"](staged, after)
    check(ns["sticky_sources"]() == (before, after), "Non-reversible staging")
    staged.write_bytes(after.replace(b"return (b,offset)", b"return (b,y)"))
    try:
        ns["sticky_sources"]()
    except SystemExit:
        pass
    else:
        raise ValueError("Unexpected change was accepted")
    staged.write_bytes(after)
    return before.decode(), after.decode()


def between(text, start, end):
    at = text.index(start)
    return text[at:text.index(end, at)]


def sources(work, before, after):
    # Only the fields touched by this geometry code are required. Keep the
    # compiler's real box types, methods and math. Omit the CSS pseudo field
    # and the unused text, grid, fonts and DOM state of the enclosing tree.
    pkg = BROWSER / "pkg"
    (work / "LICENSE").write_bytes((BROWSER / "LICENSE").read_bytes())
    (work / "workspace.blood").write_text('Workspace { members: ["base", "layout"], toolchain: "0.0.21" }\n')
    (work / "base").mkdir()
    (work / "base/package.blood").write_text('Package { name: "base", caps: [] }\n')
    base = (pkg / "base/base.blood").read_text().split("/// The smallest rectangle holding both.")[0]
    (work / "base/base.blood").write_text(base)
    dest = work / "layout"
    dest.mkdir()
    (dest / "package.blood").write_text('Package { name: "layout", caps: [.Stdio], deps: [Dep { name: "base" }] }\n')
    box = before[:before.index("/// One line box")].replace("    pub pseudo: css.Pseudo = .None\n", "")
    pin = between(before, "/// Normal-flow position", "/// Used track sizes")
    tree = "pub struct Tree {\n    pub pins:Vec<Pin> = []\n    pub boxes:Vec<LBox>\n}\n"
    math = between((pkg / "layout/style.blood").read_text(), "pub fn fmax(", "/// A length as Chrome")
    clamp = next(x for x in (pkg / "layout/flow.blood").read_text().splitlines() if x.startswith("pub fn within("))
    old = before[before.index("pub fn Tree.scroll_to("):].replace("Tree.scroll_to(", "Tree.old_scroll_to(")
    old = old.replace("Tree.repin(", "Tree.old_repin(").replace("t.repin(", "t.old_repin(")
    current = after[after.index("pub fn Tree.page_rect("):]
    (dest / "tree.blood").write_text("\n".join((box, pin, tree, math, clamp, old, current)))
    (dest / "probe.blood").write_bytes((HERE / "probe.blood").read_bytes())


def compare(output, rows):
    modes = {6: "cell", 5: "row", 4: "group", 0: "static"}
    check(len(rows) == len(output) == 36 and len({tuple(x[:2]) for x in rows}) == 36, "Missing or duplicate case")
    results = []
    for case, line in zip(rows, output):
        part, *offsets, before, after = json.loads(line)
        mode, position = case[:2]
        check(modes[part] == mode and offsets == case[2:6], "Wrong scene or offsets")
        check(before == case[6:9], f"Control disagrees with recorded Flesh at {mode}/{position}")
        check(after == case[9:], f"Candidate geometry differs at {mode}/{position}")
        if mode in ("static", "group"):
            check(after == before, "Control regression")
        results.append([mode, position, before, after])
    return results


def main(work):
    check(work.parent == Path("/private/tmp") and work.name.startswith("flesh-sticky-"), "Use private scratch")
    check(work.resolve() == work and not work.exists(), "Preserve existing paths")
    check(SDK.resolve() == SDK and build.tree_id(SDK) == build.INPUTS[2][3], "SDK changed")
    recorded = json.loads((HERE / "baseline.json").read_bytes())
    check(sha(build.OUTPUT) == recorded["binarySHA256"], "Wrong browser baseline")
    os.umask(0o077)
    work.mkdir(mode=0o700)
    before, after = candidate(work)
    sources(work, before, after)
    env = environment()
    for key, name in [("HOME","home"), ("TMPDIR","tmp"), ("BLOOD_CACHE_DIR","cache"), ("BLOOD_PKG_CACHE","pkgs")]:
        (work / name).mkdir()
        env[key] = str(work / name)
    env.update(BLOOD_STD_STORE=str(SDK / "std-store"), BLOOD_DEV_BACKEND="llvm")
    out = work / "probe"
    subprocess.run([SDK / "blood", "build", "layout.main", *build.build_flags(False),
                    "--no-color", "--all-errors", "-o", out], cwd=work, env=env, check=True, timeout=90)
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", out], check=True, timeout=5)
    lines = subprocess.check_output([out], cwd=work, env=env, timeout=4, text=True).splitlines()
    results = compare(lines, recorded["rows"])
    print(json.dumps(dict(
        scope="Native Blood layout methods on supplied boxes. Point inside clipped rectangle only. "
              "No DOM, port discovery, paint, stacking, elementFromPoint, click dispatch or browser timing.",
        engine=build.BROWSER_REV, controlSource=build.source_id(), compilerSHA256=sha(SDK / "blood"),
        patchSHA256=sha(HERE / "table.patch"), baselineSHA256=sha(HERE / "baseline.json"),
        testSHA256=sha(HERE / "probe.blood"), runnerSHA256=sha(Path(__file__)),
        candidateTreeSHA256=hashlib.sha256(after.encode()).hexdigest(), probeSHA256=sha(out),
        checks="Reversible staging, tamper rejection, geometry controls and edge guards passed",
        columns=["mode","position","control [top,height,inside]","candidate [top,height,inside]"], rows=results)))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
