#!/usr/bin/env python3
"""Classify a pull request's changed paths into what CI has to run.

Reads paths on stdin, one per line, as `git diff --name-only` prints them, and
writes GitHub Actions outputs:

  run_quick=true|false   the non-QEMU suite (tests/run_all.py --quick)
  run_qemu=true|false    the QEMU suites (tests/run_all.py --only-skipped)
  run_docs=true|false    the documentation gate (tests/test_docs.py)
  reason=<one line>      why, for the job log

Fail-closed by design. Every path falls in one of five buckets, and the two
buckets that can skip work are allow-lists:

  DOC        documentation only. The only bucket that can skip the quick suite.
  ALL        the CI itself, or the runner. Always runs everything, because a
             filter bug must never be able to hide a suite.
  KERNEL     anything that can change the kernel binary or the shell, including
             the compiler backends that build it. Always runs everything.
  QUICK_ONLY a path that can break the non-QEMU suite but cannot alter the
             kernel: the agent and AI trees, benchmarks, examples, and test
             files that are not QEMU suites. Runs the quick suite, skips QEMU.
  OTHER      not recognised, so it is treated exactly like KERNEL.

An empty path list runs everything.
"""
import sys

DOC_PREFIXES = ("docs/",)
DOC_SUFFIX = ".md"

# Never skip anything for these: the filter and the runner decide what runs.
ALL_PREFIXES = (".github/",)
ALL_FILES = ("tests/run_all.py",)

# A change here can change the kernel binary or the shell, so everything runs.
KERNEL_PREFIXES = ("kernel/", "scripts/", "selfhost/", "bootstrap/", "std/", "runtime/")
KERNEL_FILES = ("interp.py", "ir.py", "iropt.py", "irprofile.py", "irx64.py", "x64.py",
                "x64gen.py", "hs.py", "gcrt.py")
KERNEL_TEST_PREFIXES = (
    # The launch helper every QEMU suite now starts QEMU through, and the gate on
    # the helper itself: a change to either can only be shown safe by the QEMU
    # suites, so it has to run them.
    "tests/qemu_launch", "tests/test_qemu_launch",
    "tests/test_shell_", "tests/test_xkernel", "tests/test_kernel_ir", "tests/test_kush",
    "tests/test_vol", "tests/test_kvol", "tests/test_ahci", "tests/test_nvme",
    "tests/test_xhci", "tests/test_usb_", "tests/test_uefi", "tests/test_gui_",
    "tests/test_desktop_", "tests/test_console_", "tests/test_command_console",
    "tests/test_font", "tests/test_kfont", "tests/test_winscale", "tests/test_winkey",
    "tests/test_win", "tests/test_pci", "tests/test_ksurface", "tests/test_kcomp",
    "tests/test_mbmodules", "tests/test_owned_", "tests/test_low_elf",
    "tests/test_address_space", "tests/test_linux_static", "tests/test_serialwait",
    "tests/test_timer_irq", "tests/test_keyboard_queue", "tests/test_mouse_",
    "tests/test_klink", "tests/x64gen.py", "tests/test_kpm",
)

# Can break the non-QEMU suite, cannot alter the kernel.
QUICK_ONLY_PREFIXES = ("ai/", "agent/", "bench/", "evals/", "examples/", "tests/",
                       "native/", "trader/", "editors/", "legacy/")
QUICK_ONLY_FILES = ("fmt.py", "lsp.py", "arm64.py", "a64build.py", "a64shim.py")


def bucket(p):
    if p.endswith(DOC_SUFFIX) or p.startswith(DOC_PREFIXES):
        return "DOC"
    if p.startswith(ALL_PREFIXES) or p in ALL_FILES:
        return "ALL"
    if p.startswith(KERNEL_TEST_PREFIXES) or p in KERNEL_FILES or p.startswith(KERNEL_PREFIXES):
        return "KERNEL"
    if p.startswith(QUICK_ONLY_PREFIXES) or p in QUICK_ONLY_FILES:
        return "QUICK_ONLY"
    return "OTHER"


def classify(paths):
    """-> (run_quick, run_qemu, run_docs, reason)"""
    paths = [str(p).strip() for p in paths if p is not None and str(p).strip()]
    if not paths:
        return True, True, True, "no changed paths to judge; running everything"
    buckets = {p: bucket(p) for p in paths}
    for name, why in (("ALL", "the CI or the runner changed"),
                      ("OTHER", "unrecognised path"),
                      ("KERNEL", "a path that can change the kernel changed")):
        hits = sorted(p for p, b in buckets.items() if b == name)
        if hits:
            return True, True, True, "%s: %s; running everything" % (why, hits[0])
    if all(b == "DOC" for b in buckets.values()):
        return False, False, True, "documentation only; the docs gate is enough"
    return True, False, True, "no path that can change the kernel changed; skipping the QEMU suites"


def main(argv):
    paths = sys.argv[1:] or sys.stdin.read().splitlines()
    try:
        run_quick, run_qemu, run_docs, reason = classify(paths)
    except Exception as e:  # a broken classifier must run everything, never less
        run_quick, run_qemu, run_docs = True, True, True
        reason = "classifier error %r; running everything" % (e,)
    for line in ("run_quick=%s" % str(run_quick).lower(),
                 "run_qemu=%s" % str(run_qemu).lower(),
                 "run_docs=%s" % str(run_docs).lower(),
                 "reason=%s" % reason):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
