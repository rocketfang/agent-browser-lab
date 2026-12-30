"""Optional Apple Silicon experiment. Only the private compiler links the C pool."""
import argparse
from contextlib import contextmanager
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import time

from build import HERE, INPUTS, OUTPUT, SDK, WORK, build_flags, check, sha, source_id, stage, tree_id
from client import UsageV4
from low_memory import COMPILER, SOURCE, SOURCES, TOOLS, environment, fresh, identity, proof_source, staged_hash

LAB = TOOLS / "disk-trial"
BLOOD = LAB / "blood"
STORE = LAB / "std-store"
C_SOURCE = HERE / "compiler/heap.c"
HEAP_ID = "34042552fe4bf004f4f0fcf801247a40f22227aa4e4a3bf791c34ad2b9e1e8ad"
TEST_ID = "44d14870a8df282332631ecc50b3783e8e5f85e863c9299ea5962eca963c84bc"
MANIFEST = "38bbfb9e0e5199945182bb35773918a35134d5d3ff907b4b11de1ee06b3aa0e9"

# A package with an Ffi stanza must enumerate all of the pinned compiler's
# own extern declarations, even those for other hosts and tests.
SYMBOLS = """
AssignProcessToJobObject BCryptGenRandom CreateDirectoryW CreateJobObjectW CreateMutexW
CreateNamedPipeW FlushFileBuffers FreeLibrary GetExitCodeProcess GetModuleFileNameW
GetModuleHandleA GetModuleHandleExA GetModuleHandleExW GetNamedPipeClientProcessId GetProcAddress
GlobalMemoryStatusEx IsProcessInJob LoadLibraryExW LocalFree OpenJobObjectW OpenProcess
ReleaseMutex ResumeThread SetEndOfFile SetFilePointerEx SetInformationJobObject
TerminateJobObject __b2_stage_ids_ptr _putenv_s alarm chdir clearenv close connect dladdr dlclose
dlinfo dlopen dlsym dup2 dup3 fflush fork ftruncate getpgid getppid getsid madvise memcpy
memfd_create memmove memset mmap mprotect munmap prctl pthread_is_threaded_np
pthread_jit_write_protect_np recvmsg sendmsg setenv setpgid sigaltstack sys_icache_invalidate
syscall sysconf unsetenv usleep waitid mkfifo symlink chmod bsearch umask
posix_spawnattr_getflags posix_spawnattr_getpgroup posix_spawnattr_getsigmask
posix_spawnattr_getsigdefault fopen fputs fclose clock_gettime posix_memalign shmget shmctl
waitpid dup rename @indirect
""".split()


def config():
    env = {k: v for k, v in environment().items() if k in {
        "MallocSpaceEfficient", "MallocMaxMagazines", "MallocMaxMediumMagazines", "MallocLargeCache",
        "MallocAggressiveMadvise", "MallocMediumSpaceEfficient", "BLOOD_QUERY_PROFILE",
        "BLOOD_QUERY_V2_COLD", "BLOOD_QUERY_CACHE_MB", "BLOOD_DAEMON", "BLOOD_OBJ_CACHE",
        "BLOOD_JOBS", "BLOOD_THREADS", "BLOOD_TOOLCHAIN_AUTO", "BLOOD_TOOLCHAIN", "BLOOD_OFFLINE"}}
    env.update(PATH="/usr/bin:/bin:/usr/sbin:/sbin", HOME=str(LAB / "local"), LC_ALL="C",
               TMPDIR=str(LAB / "tmp"), CLANG_MODULE_CACHE_PATH=str(LAB / "cache"),
               BLOOD_CACHE_DIR=str(LAB / "cache"), BLOOD_PKG_CACHE=str(LAB / "pkg"),
               GIT_TERMINAL_PROMPT="0")
    return env


def private_manifest():
    path = SOURCE / "compiler/package.blood"
    check(sha(path) == MANIFEST, "Unexpected compiler package")
    ffi = ('    ffi: Ffi { symbols: ' + json.dumps(SYMBOLS) +
           ', macos: Link { c_sources: ["flesh_heap.c"], c_flags: ["-O2"] } }\n')
    line = "    trust: .Compiler\n"
    return path.read_text().replace(line, line + ffi)


@contextmanager
def compile_inputs():
    """Stage only in the verified, disposable compiler source directory."""
    original = SOURCE / "compiler/package.blood"
    backup = LAB / "preserved.blood"
    staged = LAB / "compiler-package.blood"
    helper = SOURCE / "compiler/flesh_heap.c"
    heap = LAB / "heap.c"
    for path in (backup, staged, heap, helper):
        fresh(path)
    with staged.open("x") as f:
        f.write(private_manifest())
    with heap.open("xb") as f:
        f.write(C_SOURCE.read_bytes())
    expanded = sha(staged)
    try:
        original.rename(backup)
        staged.rename(original)
        heap.rename(helper)
        yield
    finally:
        if helper.exists():
            fresh(heap)
            check(sha(helper) == HEAP_ID, "Unexpected compiler helper")
            helper.rename(heap)
        if backup.exists():
            if original.exists():
                fresh(staged)
                check(sha(original) == expanded, "Unexpected compiler manifest")
                original.rename(staged)
            check(sha(backup) == MANIFEST, "Changed manifest backup")
            backup.rename(original)
        check(staged_hash() == SOURCES, "Restore the private source before reuse")


def audit(path, *, compiler):
    check(path.resolve() == path and path.is_file(), "Missing executable or unexpected link")
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", path], check=True)
    libs = subprocess.check_output(["/usr/bin/otool", "-L", path], text=True).splitlines()[1:]
    check(len(libs) == 1 and libs[0].strip().startswith("/usr/lib/libSystem.B.dylib "), "Unexpected linkage")
    imports = set(subprocess.check_output(["/usr/bin/nm", "-u", path], text=True).split())
    check(("_malloc_zone_from_ptr" in imports) == compiler
          and (b"FLESH_BUILD_MEMORY_FD" in path.read_bytes()) == compiler, "Wrong allocator")
    if compiler:
        check(not imports.intersection({"_malloc", "_free", "_calloc", "_posix_memalign", "_realloc"}),
              "Incomplete compiler pool")
    else:
        check("_malloc" in imports, "Unexpected application allocator")
    print(path.name, sha(path))


def idle_pressure():
    pressure = subprocess.check_output(["/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level"])
    check(pressure.strip() == b"1", "Requires normal system memory pressure")


@contextmanager
def scratch(tag, mb):
    """The caller owns the isolated file until it can be retired after the trial."""
    check(mb in (8, 64, 1024) and re.fullmatch(r"[a-z0-9-]{1,48}", tag), "Unexpected backing")
    path = LAB / (tag + ".memory")
    fresh(path)
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        os.ftruncate(fd, mb * 1048576)
        yield path, fd
    finally:
        os.close(fd)
        print("Private scratch file", path, mb, "MiB")


def probe(env):
    test = HERE / "compiler/test.c"
    check(sha(test) == TEST_ID, "Unexpected test")
    out = LAB / "pool-check"
    fresh(out)
    subprocess.run(["/usr/bin/clang", "-O2", "-fno-builtin", "-fvisibility=hidden",
                    "-Wall", "-Wextra", "-Werror", "-o", out, test], env=env, cwd=LAB, check=True)
    with scratch("probe", 8) as (_, fd):
        rd = os.dup(fd)
        try:
            subprocess.run([out], cwd=LAB, env=dict(env, FLESH_BUILD_MEMORY_FD=str(fd),
                                                    FLESH_HEAP_READ_FD=str(rd)),
                           pass_fds=(fd, rd), timeout=30, check=True)
        finally:
            os.close(rd)


def compile_with_heap(env, args, cwd, tag, mb=0):
    idle_pressure()
    receipt = LAB / (tag + ".trial.json")
    fresh(receipt)
    data = dict(tag=tag, mib=mb, compiler=sha(BLOOD))
    lib = ctypes.CDLL("/usr/lib/libproc.dylib")

    def run(fds=()):
        start = time.monotonic()
        child_env = dict(env)
        if fds:
            child_env["FLESH_BUILD_MEMORY_FD"] = str(fds[0])
        child = subprocess.Popen([BLOOD, *args], cwd=cwd, env=child_env, pass_fds=fds)
        peak = rss = 0
        try:
            while child.poll() is None:
                sample = UsageV4()
                if lib.proc_pid_rusage(child.pid, 4, ctypes.byref(sample)) == 0:
                    peak = max(peak, sample.peak)
                    rss = max(rss, sample.resident)
                try:
                    child.wait(timeout=.12 if mb < 1024 else .65)
                except subprocess.TimeoutExpired:
                    pass
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
            data.update(rss=rss, peak=peak, seconds=round(time.monotonic() - start, 3), exit=child.returncode)

    if mb:
        with scratch(tag, mb) as (path, fd):
            run((fd,))
            st = os.fstat(fd)
            with path.open("rb") as f:
                digest = hashlib.file_digest(f, "sha256").hexdigest()
            data["backing"] = dict(size=st.st_size, inode=st.st_ino, mtime=st.st_mtime_ns,
                                   blocks=st.st_blocks, sha256=digest)
    else:
        run()
    with receipt.open("x") as file:
        json.dump(data, file, indent=2)
    check(data["exit"] == 0, "Compiler failed")
    if mb:
        check(data["backing"]["blocks"] > 0, "No file-backed allocations detected")
    return data


def compare(env):
    base = TOOLS / "proof"
    check((base / "app/proof.blood").read_text() == proof_source(), "Changed proof")
    ref = sha(base / "stock/proof")
    check(ref == sha(base / "shared/proof"), "Missing baseline comparison")
    library = tree_id(STORE)
    records = []
    report = LAB / "matched.proof.json"
    fresh(report)
    for i, amount in enumerate([0, 64, 64, 0]):
        tag = f"matched-{i}"
        dest = LAB / tag
        dest.mkdir(mode=0o700)
        out = dest / "proof"
        record = compile_with_heap(env, ["build", "demo.main", "--db", dest / "db", *build_flags(False),
                                         "--self-profile", "--all-errors", "--no-color", "-o", out], base, tag, amount)
        check(sha(out) == ref and subprocess.check_output([out], cwd=dest, env=env, timeout=8)
              == b'"records 24300"\n', "Proof differs from the pinned compiler")
        records.append(dict(record, library=library, proof=ref))
    with report.open("x") as f:
        json.dump(records, f, indent=2)


def verify():
    compiler = sha(BLOOD)
    library = tree_id(STORE)
    expected = sha(TOOLS / "proof/stock/proof")
    check(expected == sha(TOOLS / "proof/shared/proof"), "Baseline no longer matches")
    records = json.loads((LAB / "matched.proof.json").read_text())
    check([r["mib"] for r in records] == [0, 64, 64, 0], "Incomplete proof")
    for i, row in enumerate(records):
        tag = f"matched-{i}"
        receipt = json.loads((LAB / (tag + ".trial.json")).read_text())
        check(row == dict(receipt, proof=expected, library=library)
              and row["compiler"] == compiler and row["tag"] == tag and row["exit"] == 0,
              "Inconsistent compiler proof")
        if row["mib"]:
            check(row["backing"]["size"] == 64 * 1048576 and row["backing"]["blocks"] > 0, "No backing")
        print(tag, row["seconds"], "seconds", round(row["peak"] / 1048576, 2), "MiB peak footprint")


def build_app(env, tag, *, candidate=False):
    check(re.fullmatch(r"[a-z][a-z0-9-]{0,30}", tag) and not tag.startswith(("sealed", "matched", "probe")),
          "Choose a fresh lower-case build label")
    db = LAB / (tag + "-db")
    output = WORK / ("flesh-" + tag) if candidate else OUTPUT
    for path in (output, db, LAB / (tag + ".trial.json"), LAB / (tag + ".memory")):
        fresh(path)
    output.parent.mkdir(exist_ok=True)
    (WORK / "tmp").mkdir(exist_ok=True)
    before = source_id()
    stage("grouped")
    check(tree_id(INPUTS[0][0]) == INPUTS[0][3] and source_id() == before, "Changed input")
    env.update(BLOOD_PKG_CACHE=str(WORK / "pkgs"), TMPDIR=str(WORK / "tmp"), BLOOD_QUERY_V2_COLD="1")
    compile_with_heap(env, ["build", "flesh.main", "--db", db, *build_flags(True), "--self-profile",
                            "--all-errors", "--no-color", "-o", output], WORK, tag, 1024)
    audit(output, compiler=False)
    version = subprocess.check_output([output, "--version"], text=True, env=env).strip()
    check(source_id() == before and version.endswith(f" {before} grouped"), "Inconsistent application version")
    print(version)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("probe", "compiler", "library", "compare", "verify", "build"))
    cli.add_argument("--tag", default="release")
    cli.add_argument("--candidate", action="store_true",
                     help="build into build/flesh/flesh-<tag> while preserving dist/flesh")
    args = cli.parse_args()
    if args.candidate and args.action != "build":
        cli.error("--candidate requires build")
    check(os.uname().sysname == "Darwin" and os.uname().machine == "arm64"
          and os.sysconf("SC_PAGE_SIZE") == 16384, "Requires Apple Silicon and 16 KiB pages")
    os.umask(0o077)
    for path in (LAB, WORK, COMPILER, TOOLS, SOURCE, C_SOURCE, C_SOURCE.with_name("test.c"),
                 BLOOD, STORE, TOOLS / "proof", TOOLS / "compared", OUTPUT, WORK / "tmp", WORK / "pkgs"):
        check(path.resolve() == path, f"Unexpected link at {path}")
    for path, _, _, expected in INPUTS:
        check(path.resolve() == path and tree_id(path) == expected, f"Unexpected input at {path}")
    check(staged_hash() == SOURCES and sha(C_SOURCE) == HEAP_ID and (TOOLS / "compared").read_text() == identity(),
          "Finish the normal low_memory comparison first")
    if args.action != "verify":
        idle_pressure()
    for path in [LAB, *(LAB / n for n in ("local", "pkg", "cache", "tmp"))]:
        if args.action == "probe":
            path.mkdir(mode=0o700, exist_ok=True)
        st = path.lstat()
        check(path.resolve() == path and path.is_dir() and st.st_uid == os.getuid()
              and stat.S_IMODE(st.st_mode) == 0o700, "Private directory required")
    env = config()
    if args.action == "probe":
        return probe(env)
    if args.action == "compiler":
        fresh(BLOOD)
        fresh(LAB / "boot-db")
        with compile_inputs():
            subprocess.run([SDK / "blood", "build", "blood.drive.main", "--db", LAB / "boot-db",
                            "--dev", "--self-profile", "--all-errors", "--no-color", "-o", BLOOD],
                           cwd=SOURCE, env=env, check=True)
        return audit(BLOOD, compiler=True)
    audit(BLOOD, compiler=True)
    env.update(BLOOD_DEV_BACKEND="llvm", BLOOD_STD_STORE=str(STORE))
    if args.action == "library":
        fresh(STORE)
        env.update(BLOOD_STD_STORE="0", BLOOD_QUERY_V2_COLD="0")
        compile_with_heap(env, ["build", "--std-store", STORE, "--no-color"], SOURCE, "sealed")
        print("Standard library", tree_id(STORE))
        return
    check(json.loads((LAB / "sealed.trial.json").read_text())["compiler"] == sha(BLOOD), "Changed compiler")
    if args.action == "compare":
        compare(env)
    verify()
    if args.action == "build":
        build_app(env, args.tag, candidate=args.candidate)


def stop(*_):
    raise InterruptedError("Compiler experiment interrupted")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, stop)
    main()
