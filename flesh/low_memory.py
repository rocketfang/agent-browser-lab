"""Optional source build for memory-constrained, single-program experiments."""
import argparse
import hashlib
import io
import os
import subprocess
import tarfile
import urllib.request
from pathlib import Path

from build import BROWSER_VERSION, HERE, INPUTS, OUTPUT, PROFILES, SDK, WORK
from build import build_flags, check, sha, source_id, stage, tree_id

SOURCE = WORK / "compiler-lab"
TOOLS = WORK / "compiler-tools"
COMPILER = TOOLS / "blood"
STD = TOOLS / "std-store"
PATCH = HERE / "layout-pool.patch"
REV = "37743b769c9addf5c6ed0357caede6d6e8979992"
ARCHIVE = "2fc4eebb56b791863f6ab5007d7a7b2fa78a3f5c30d291ad7af9e81bd2e3487d"
CHANGES = "202ef3a020e192279425307c67e552f91942ce7e6abf5faf428cd07b2971cc18"
SOURCES = "ff7b19a4caba47f2806403dc12b645f250b512bc2ee964eda9c15a33ff9d4275"
PACKAGES = ("std", "compiler", "pkg/verify", "pkg/binfmt", "pkg/diff", "pkg/core")


def staged_hash():
    digest = hashlib.sha256()
    for path in sorted(SOURCE.rglob("*"), key=lambda p: p.relative_to(SOURCE).as_posix()):
        name = path.relative_to(SOURCE).as_posix()
        check(not path.is_symlink(), f"Unexpected link {path}")
        if not name.startswith(".blood/") and path.is_file():
            digest.update(name.encode() + b"\0" + bytes.fromhex(sha(path)))
    return digest.hexdigest()


def prepare():
    check(not SOURCE.exists() and not TOOLS.exists(), "Retain the existing compiler experiment")
    url = f"https://codeload.github.com/anomalyco/blood/tar.gz/{REV}"
    with urllib.request.urlopen(url, timeout=90) as stream:
        compressed = stream.read(90_000_001)
    check(hashlib.sha256(compressed).hexdigest() == ARCHIVE, "Unexpected Blood archive")
    SOURCE.mkdir(mode=0o700)
    with tarfile.open(fileobj=io.BytesIO(compressed)) as archive:
        total = 0
        for entry in archive:
            if not entry.isfile():
                continue
            prefix, _, name = entry.name.partition("/")
            allowed = name in ("LICENSE", "THIRD-PARTY-NOTICES.md", "UNICODE-LICENSE.txt")
            if not allowed and not (name.endswith(".blood") and name.startswith(tuple(x + "/" for x in PACKAGES))):
                continue
            total += entry.size
            check(total <= 120_000_000 and prefix == "blood-" + REV and not Path(name).is_absolute()
                  and ".." not in Path(name).parts, "Unexpected compiler source")
            path = SOURCE / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as output:
                output.write(archive.extractfile(entry).read())
    members = ", ".join(f'"{p}"' for p in PACKAGES)
    with (SOURCE / "workspace.blood").open("x") as manifest:
        manifest.write("Workspace {\n    members: [" + members + "]\n}\n")
    subprocess.run(["/usr/bin/patch", "-p1", "-f", "-F", "0", "-i", PATCH], cwd=SOURCE, check=True)
    check(staged_hash() == SOURCES, "Staged compiler sources differ")
    TOOLS.mkdir(mode=0o700)
    for section in ("tmp", "cache", "pkgs"):
        (TOOLS / section).mkdir(mode=0o700)


def environment():
    return dict(os.environ, BLOOD_QUERY_PROFILE="1", BLOOD_QUERY_V2_COLD="1", BLOOD_QUERY_CACHE_MB="32",
                BLOOD_JOBS="1", BLOOD_THREADS="1", BLOOD_TOOLCHAIN_AUTO="0", BLOOD_TOOLCHAIN="local",
                BLOOD_DAEMON="0", BLOOD_OFFLINE="1", BLOOD_OBJ_CACHE="0", GIT_TERMINAL_PROMPT="0",
                BLOOD_CACHE_DIR=str(TOOLS / "cache"), BLOOD_PKG_CACHE=str(TOOLS / "pkgs"),
                TMPDIR=str(TOOLS / "tmp"), MallocSpaceEfficient="1", MallocAggressiveMadvise="1",
                MallocMaxMagazines="1", MallocMaxMediumMagazines="1",
                MallocMediumSpaceEfficient="1", MallocLargeCache="0")


def fresh(path):
    check(not path.exists() and not path.is_symlink(), f"Preserve existing {path}")


def compile_entry(driver, cwd, entry, target, database=None, optimize=False, incremental=False):
    fresh(target)
    cmd = [driver, "build", entry]
    if database:
        cmd.extend(["--db", database])
    env = environment()
    if driver == COMPILER or entry != "blood.drive.main":
        cmd.extend(build_flags(optimize))
        env.update(BLOOD_STD_STORE=str(STD if driver == COMPILER else SDK / "std-store"), BLOOD_DEV_BACKEND="llvm")
    else:
        cmd.append("--dev")
    if cwd == WORK:
        env.update(BLOOD_PKG_CACHE=str(WORK / "pkgs"), TMPDIR=str(WORK / "tmp"),
                   BLOOD_QUERY_V2_COLD="0" if incremental else "1")
    subprocess.run([*cmd, "--self-profile", "--all-errors", "--no-color", "-o", target],
                   cwd=cwd, env=env, check=True)
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", target], check=True)
    print(target.name, sha(target))


def standard_library():
    fresh(STD)
    env = environment()
    env.update(BLOOD_QUERY_V2_COLD="0", BLOOD_STD_STORE="0", BLOOD_DEV_BACKEND="llvm")
    subprocess.run([COMPILER, "build", "--std-store", STD, "--no-color"], cwd=SOURCE, env=env, check=True)


def proof_source():
    """Exercise repeated, nested generic layouts and runtime JSON serialization."""
    lines = ["namespace demo", "struct Cell<T> { item: T }",
             "struct Slot<T> { stored: Cell<T>, changes: Vec<T> = [] }"]
    for i in range(90):
        lines.append(f"struct Row{i} {{ count: u64 = {i+1} }}")
    lines.append("struct State {")
    for i in range(90):
        lines.append(f"    row{i}: Slot<Row{i}> = Slot {{ stored: Cell {{ item: Row{i} {{}} }} }}")
    lines.append("}")
    for i in range(180):
        lines.extend(["@inline(never)",
                      f"fn read{i}(state: State, k: u64) -> u64 {{ state.row{i%90}.stored.item.count + k + {i} }}"])
    lines.extend(["pub fn main() -> u8 needs { std.sys.Stdio } {", "    let s = State {}", "    let k: u64 = 0"])
    for i in range(180):
        lines.append(f"    k = read{i}(s, k)")
    lines.extend(['    let line = std.json.encode("records $k")',
                  r'    std.sys.Stdio.write_out("$line\n") ?? return 1', "    0", "}"])
    return "\n".join(lines) + "\n"


def compare():
    base = TOOLS / "proof"
    fresh(base)
    (base / "app").mkdir(parents=True)
    (base / "workspace.blood").write_text('Workspace {\n members: ["app"]\n toolchain: "0.0.21"\n}\n')
    (base / "app/package.blood").write_text('Package {\n name: "demo"\n caps: [.Stdio]\n}\n')
    (base / "app/proof.blood").write_text(proof_source())
    for name, compiler in (("stock", SDK / "blood"), ("shared", COMPILER)):
        path = base / name / "proof"
        path.parent.mkdir()
        compile_entry(compiler, base, "demo.main", path, None if name == "stock" else TOOLS / "proof-db")
        check(subprocess.check_output([path], cwd=path.parent, timeout=3) == b'"records 24300"\n',
              "Unexpected proof program output")
    check((base / "stock/proof").read_bytes() == (base / "shared/proof").read_bytes(),
          "Proof programs differ. Stop and investigate.")
    with (TOOLS / "compared").open("x") as receipt:
        receipt.write(identity())


def identity():
    return "\n".join((sha(COMPILER), sha(SDK / "blood"), tree_id(STD),
                      sha(TOOLS / "proof/stock/proof"), sha(TOOLS / "proof/shared/proof"))) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "compiler", "library", "compare", "build"))
    parser.add_argument("--engine", choices=PROFILES, default="compact")
    parser.add_argument("--optimize", action="store_true", help="emit Flesh in release mode at -O2")
    parser.add_argument("--incremental", action="store_true",
                        help="store reusable compiler queries in the private app database")
    args = parser.parse_args()
    check(os.uname().sysname == "Darwin" and os.uname().machine == "arm64", "Apple Silicon macOS only")
    for path in (WORK, SOURCE, TOOLS, PATCH, COMPILER, STD, OUTPUT, WORK / "tmp",
                 TOOLS / "app-db", TOOLS / "proof", TOOLS / "tmp", TOOLS / "compared"):
        check(path.resolve() == path, f"Unexpected link at {path}")
    check(sha(PATCH) == CHANGES, "Unexpected source patch")
    for directory, _, _, expected in INPUTS:
        check(directory.resolve() == directory and tree_id(directory) == expected,
              f"Missing or changed input {directory}. Run the regular preparation first.")
    if args.action == "prepare":
        prepare()
        return
    check(staged_hash() == SOURCES, "Modified compiler experiment")
    if args.action == "compiler":
        compile_entry(SDK / "blood", SOURCE, "blood.drive.main", COMPILER)
    elif args.action == "library":
        standard_library()
    elif args.action == "compare":
        compare()
    else:
        check((TOOLS / "compared").read_text() == identity(), "Recheck the compiler and library")
        fresh(OUTPUT)
        (WORK / "tmp").mkdir(exist_ok=True)
        OUTPUT.parent.mkdir(exist_ok=True)
        stage(args.engine)
        print("Flesh", BROWSER_VERSION, source_id(), args.engine, "compiler", sha(COMPILER), flush=True)
        compile_entry(COMPILER, WORK, "flesh.main", OUTPUT, TOOLS / "app-db",
                      args.optimize, args.incremental)


if __name__ == "__main__":
    main()
