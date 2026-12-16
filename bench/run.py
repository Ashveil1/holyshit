#!/usr/bin/env python3
"""Benchmarks: hs xbuild vs CPython on twin programs (bench/<name>.holy / .py).

    python3 bench/run.py [name ...] [--timeout SEC]

Checks that both print the same output, then reports wall time and peak RSS.
A case that exceeds --timeout (default 60 s) is reported as TIMEOUT.

A case the x64 backend refuses because its userland subset has no runtime for
a freestanding-only builtin (X64_FREESTANDING_ONLY) is a named skip, counted
at the end: that is a known limit of the backend, not a build failure. Every
other build failure, and every wrong-output or timeout case, counts as bad and
makes this script exit 1, so a CI step that pipes its output through tee needs
pipefail to fail on it.

A .holy with no .py twin has nothing to compare against, so it is timed and
reported as `no twin` rather than called DIFFERENT, and counted in its own
line at the end. bench/a19_dict_benchmark.holy is that case: it is the A19
preflight benchmark, its numbers are wall-clock by nature, and it could not be
built for x64 at all until ticks() gained a userland runtime, which is why the
missing twin only started to matter then.
"""
import os, re, resource, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# Builtins the x64 backend emits only in freestanding (kernel) images, so a
# userland program that calls one is refused at compile time. This list
# mirrors the freestanding-only set in x64gen.py and is copied rather than
# imported on purpose: be.holy is generated from x64gen.py and irx64.py, so
# importing those sources here makes this file part of the compiler's
# generated-artifact chain, and a CI-only change would then have to
# regenerate and commit a 15k-line generated file.
X64_FREESTANDING_ONLY = (
    "readkey", "readkey_code", "readkey_nav", "readkey_event",
    "mouse_event", "pmm_alloc", "pmm_total", "pmm_free",
    "mb_info", "mb_magic", "image_end", "cr2", "cr3",
    "set_cr3", "invlpg", "tlb_flush",
    "ctx_swap", "task_run", "task_init",
    "irq_off", "irq_on",
    "sched_on_tick", "sched_tick_clear",
    "syscall_register", "user_stop", "enter_user",
    "exec_enter", "user_fault_arm", "user_fault_take",
)


def x64_subset_refusal(stderr):
    """-> the builtin name when the x64 backend refused this case for the one
    reason that is not a build failure: a freestanding-only builtin called
    from a userland program. Any other refusal returns ""."""
    for line in stderr.splitlines():
        if "not in x64 subset" not in line and "is not a value (call it)" not in line:
            continue
        m = re.search(r"builtin '([^']+)'", line)
        if m and m.group(1) in X64_FREESTANDING_ONLY:
            return m.group(1)
    return ""


def run(cmd, timeout):
    t = time.time()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, None, f">{timeout}s"
    return time.time() - t, p.stdout, p.stderr


def rss_mb(cmd, timeout):
    code = ("import resource,subprocess,sys;"
            "subprocess.run(sys.argv[1:],capture_output=True);"
            "print(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss/1024)")
    try:
        p = subprocess.run([sys.executable, "-c", code] + cmd,
                           capture_output=True, text=True, timeout=timeout)
        return float(p.stdout.strip())
    except Exception:
        return float("nan")


def main(argv):
    timeout = 60
    if "--timeout" in argv:
        i = argv.index("--timeout")
        timeout = int(argv[i + 1])
        del argv[i:i + 2]
    names = argv[1:] or sorted(f[:-5] for f in os.listdir(HERE) if f.endswith(".holy"))
    if not names:
        raise SystemExit("no canonical .holy benchmark sources found")
    print(f"CPython {sys.version.split()[0]}; timeout {timeout}s")
    print(f"{'case':10} {'cpython':>10} {'hs xbuild':>10} {'ratio':>8} {'MB py':>7} {'MB hs':>7}  output")
    bad = 0
    skipped = []
    untwinned = []
    for n in names:
        exe = os.path.join(tempfile.mkdtemp(), n)
        b = subprocess.run([sys.executable, os.path.join(ROOT, "hs.py"), "xbuild",
                            os.path.join(HERE, n + ".holy"), "-o", exe],
                           capture_output=True, text=True)
        if b.returncode != 0:
            why = x64_subset_refusal(b.stderr)
            if why:
                print(f"{n:10} skip: the x64 userland subset has no runtime for "
                      f"{why}() (freestanding-only builtin), so this case cannot "
                      f"be timed on the hs side")
                skipped.append((n, why))
                continue
            print(f"{n:10} xbuild FAILED: {b.stderr.strip()[:80]}")
            bad += 1
            continue
        twin = os.path.join(HERE, n + ".py")
        ht, ho, he = run([exe], timeout)
        if ht is None:
            print(f"{n:10} {'-':>10} {'TIMEOUT':>10}  (hs {he})")
            bad += 1
            continue
        if not os.path.isfile(twin):
            mp = float("nan")
            mh = rss_mb([exe], timeout)
            print(f"{n:10} {'-':>10} {ht:9.3f}s {'-':>8} {mp:7.0f} {mh:7.0f}  no twin")
            untwinned.append(n)
            continue
        pt, po, _ = run([sys.executable, twin], timeout)
        same = "same" if (po or "").split() == (ho or "").split() else "DIFFERENT"
        if same != "same":
            bad += 1
        mp = rss_mb([sys.executable, os.path.join(HERE, n + ".py")], timeout)
        mh = rss_mb([exe], timeout)
        print(f"{n:10} {pt:9.3f}s {ht:9.3f}s {pt / ht:7.2f}x {mp:7.0f} {mh:7.0f}  {same}")
    if untwinned:
        print(f"\n{len(untwinned)} case(s) timed with no .py twin to compare "
              f"against, so their output was not checked: "
              f"{', '.join(sorted(untwinned))}")
    if skipped:
        names = ", ".join(sorted({why for _n, why in skipped}))
        print(f"\n{len(skipped)} case(s) skipped, not timed on the hs side: the x64 "
              f"backend has no userland runtime for {names}()")
    if bad:
        print(f"\n{bad} case(s) failed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
