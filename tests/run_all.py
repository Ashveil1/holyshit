#!/usr/bin/env python3
"""Run every holyshit suite: python3 tests/run_all.py [--quick] [--only-skipped] [--shard K/N]

--quick skips test_xkernel.py (needs qemu-system-x86_64 and boots 24 kernels).
--only-skipped runs just the QUICK_SKIP suites, which is what --quick leaves
out: the two together are the whole gate, and CI uses the pair to run the QEMU
suites in their own job when a change can actually reach the kernel.

--shard K/N runs the K-th of N interleaved slices of whatever this invocation
would otherwise run, so N jobs together run every suite exactly once. It exists
because the whole gate grew past the 6-hour job limit a hosted runner enforces:
run 49639151013 was cancelled at 6h00m with two suites left, which is neither a
pass nor a failure and so cannot gate anything. Interleaving (index mod N)
rather than slicing keeps the slow pinned QEMU suites, which sit at the end of
the order, spread across the shards instead of piled into the last one. A shard
that selects nothing is an error, not a green run.

Suites are discovered: every tests/test_*.py runs, except the names in
SUITE_EXCLUDE, plus the few entries in SUITE_EXTRA that the glob cannot
express. Each suite's label is the first line of its own docstring, so
adding a suite needs no edit here. QUICK_SKIP lists what --quick leaves
out (the QEMU boots and the long native suites).

Order: quick-eligible suites first, pinned ones last, each alphabetical.

"""
import ast
import glob
import os
import platform
import signal
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))

# Hard budget per suite. A suite that leaves a child holding its stdout pipe makes
# communicate() wait for an EOF that never arrives, so the gate hangs instead of
# failing: CI run 49054137179 sat silent with orphaned python3 processes until it was
# cancelled. Each suite now runs in its own session, and on timeout the whole process
# group is killed and named. The default is deliberately generous: on 2026-12-13 the
# whole quick suite took 80 minutes on a contended runner against 82 seconds the day
# before, so a tight budget would kill healthy suites and turn the gate red for the
# wrong reason. Set SUITE_TIMEOUT lower only when the runners are behaving.
SUITE_TIMEOUT = int(os.environ.get("SUITE_TIMEOUT", "1800"))



QUICK_SKIP = ("test_netguard.py", "test_keycode_native.py", "test_console_fixed.py", "test_command_console.py", "test_console_render.py", "test_owned_space.py", "test_low_elf.py", "test_linux_static.py", "test_address_space.py", "test_console_kernel.py",
              "test_console_session.py", "test_framebuffer_kernel.py", "test_kcommand.py", "test_kfont_bytes.py", "test_agent_fetch_timeouts.py", "test_ahci.py", "test_nvme.py", "test_xhci.py", "test_usb_desktop.py", "test_usb_boot.py", "test_shell_boot.py", "test_shell_disk.py", "test_shell_edit.py", "test_shell_run.py", "test_shell_run_args.py", "test_shell_recycle.py", "test_shell_files.py", "test_shell_shift.py", "test_ps2_shift.py", "test_shell_mv.py", "test_shell_quote.py", "test_shell_cd.py", "test_shell_runpath.py", "test_shell_dirs.py", "test_shell_rm.py", "test_shell_lsbig.py", "test_shell_pager.py", "test_shell_lssize.py", "test_shell_df.py", "test_shell_cwd.py", "test_shell_sync.py", "test_shell_messages.py", "test_shell_backspace.py", "test_shell_redirect.py", "test_shell_cat.py", "test_shell_slices.py", "test_shell_script.py", "test_shell_redirect_files.py", "test_shell_vars.py", "test_program_exit.py", "test_shell_status.py", "test_usb_scan.py", "test_acpi_scan.py", "test_acpi_tables.py", "test_display_scan.py", "test_display_blocks.py", "test_uefi_shell.py", "test_disk_scan.py", "test_uefi_desktop.py", "test_desktop_disk.py", "test_winscale.py", "test_winkey_any.py", "test_desktop_session.py", "test_mbmodules.py", "test_gui_session.py", "test_xkernel.py", "test_kernel_ir.py", "test_kpm.py", "test_timer_irq.py", "test_keyboard_queue.py", "test_kfont.py", "test_kfont_ext.py", "test_mouse_packet.py", "test_mouse_syscalls.py", "test_winevents.py", "test_winlifecycle.py", "test_winkeys.py", "test_wintext.py", "test_ksurface.py", "test_pci.py", "test_kcomp.py", "test_trial_input.py", "test_trial_image.py", "test_display_pixels.py", "test_trial_pixels.py", "test_ticks.py", "test_wall.py", "test_clock.py", "test_dock.py", "test_minimise.py", "test_desktop_chrome.py", "test_menubar.py", "test_focus.py", "test_move.py", "test_hover.py", "test_letterbox.py", "test_menutest.py", "test_winresize.py")

# Suites that boot QEMU but are cheap enough for the every-PR gate. QUICK_SKIP
# exists to keep the quick job inside its budget, and a suite that takes a
# couple of seconds does not threaten it: these two are pixel oracles over a
# 16x12 and a 64x48 scene. Both were pinned in QUICK_SKIP by the discovery
# change in #558 and ran in no pull request at all, which is how a compositor
# clamp that put windows off screen shipped green. A name here is a budget
# decision, so adding one is deliberate; tests/test_qemu_launch.py checks the
# two lists never overlap, and tests/test_compositing_oracles.py fails if one
# of the compositing oracles is ever pinned back into QUICK_SKIP.
QUICK_QEMU = ("test_kernel_boot_sweep.py", "test_winpaint.py", "test_winpresent.py")

# Suites are discovered from this directory instead of being listed by hand:
# a new tests/test_*.py joins the gate with no edit to a shared file, so two
# lanes adding suites at the same time no longer collide in this list. Two
# small explicit lists stay on purpose.
SUITE_EXCLUDE = (
    # on disk but not part of the gate (helpers and scratch suites)
    "test_agent_carrier_collision_gap.py",
    "test_jit_cache.py",
    "test_jit_dogfood.py",
    "test_jit_run_auto.py",
    "test_kstack_guard.py",
)
SUITE_EXTRA = (
    # run by the gate but not named test_*.py
    "test.py",
    "arm64_corpus.py",
)


def suite_label(path):
    # the suite's own docstring first line, so the label lives with the test
    try:
        with open(path, encoding="utf-8") as f:
            doc = ast.get_docstring(ast.parse(f.read()))
    except (OSError, SyntaxError, UnicodeDecodeError):
        doc = None
    if doc:
        line = " ".join(doc.strip().split("\n")[0].split())
        if line:
            return line
    return os.path.basename(path)


def discover_suites(here=None):
    # every test_*.py except the excluded ones, plus the explicit extras;
    # cheap suites first and the pinned (quick-skipped) ones last, so a red
    # run reports the fast failures before the slow ones
    here = here or HERE
    found = sorted(os.path.basename(p) for p in glob.glob(os.path.join(here, "test_*.py")))
    found = [n for n in found if n not in SUITE_EXCLUDE]
    found = found + [n for n in SUITE_EXTRA if n not in found]
    found.sort(key=lambda n: (n in QUICK_SKIP, n))
    return [(n, suite_label(os.path.join(here, n))) for n in found]


SUITES = discover_suites()

# a stale name here would silently drop or duplicate a suite, so fail loudly
_registered = [n for n, _ in SUITES]
assert len(_registered) == len(set(_registered)), "duplicate suite in SUITES"
_missing = [n for n in QUICK_SKIP if n not in _registered]
assert not _missing, "QUICK_SKIP names not discovered: %s" % (_missing,)
_absent = [n for n in SUITE_EXCLUDE + SUITE_EXTRA if not os.path.isfile(os.path.join(HERE, n))]
assert not _absent, "SUITE_EXCLUDE/SUITE_EXTRA names missing on disk: %s" % (_absent,)



SEED = os.path.join(os.path.dirname(HERE), "bootstrap", "hs-hosted-x86_64")
# ELF e_machine values for the hosts this gate runs on
ELF_X86_64 = 62
ELF_AARCH64 = 183
HOST_ELF = {"x86_64": ELF_X86_64, "amd64": ELF_X86_64, "aarch64": ELF_AARCH64, "arm64": ELF_AARCH64}


def seed_blocker():
    """-> "" when the pinned hosted seed can run here, else why it cannot.

    The seed is a Linux x86-64 ELF (bootstrap/README). On an arm64 host it
    cannot be executed at all, so every suite that drives it would fail with
    ENOEXEC: a reason that is not a defect in the suite, and one that would
    hide a real portability regression among the noise. Those suites are
    skipped with this reason and counted at the end, never silently dropped.
    """
    if not os.path.isfile(SEED):
        return "the pinned seed bootstrap/hs-hosted-x86_64 is missing"
    try:
        with open(SEED, "rb") as f:
            head = f.read(20)
    except OSError as e:
        return "the pinned seed bootstrap/hs-hosted-x86_64 cannot be read: %s" % (e.strerror or e,)
    if len(head) < 20 or head[:4] != b"\x7fELF":
        return "the pinned seed bootstrap/hs-hosted-x86_64 is not an ELF"
    machine = struct.unpack("<H", head[18:20])[0]
    host = HOST_ELF.get(platform.machine().lower())
    if host is None:
        return "this host (%s) is not x86-64 or arm64, so the seed's target is unknown" % (platform.machine(),)
    if machine != host:
        return ("the pinned seed bootstrap/hs-hosted-x86_64 is an x86-64 ELF and this host is %s"
                % (platform.machine(),))
    return ""


HOST_REFUSALS = (
    # the suite tried to execute something built for another target
    "Exec format error",
    # the suite refuses by design on a host that is not x86-64
    "requires Linux x86-64",
)

# Suites that need an x86-64 host and cannot be run anywhere else: they drive
# something that only ever runs the x86-64 target - hs.py cc, which builds the
# self-hosted compiler and then executes it - so off x86-64 they are skipped
# before they run, with this reason, instead of failing and being reclassified
# afterwards. The inference in target_cannot_run() is the fallback for suites
# nobody listed; this is the explicit statement the arm64 lane needs, because a
# lane that is red for a known reason is a lane nobody reads.
#
# tests/test_run_all_suites.py checks every name here is a discovered suite, so
# the list cannot rot to a typo that silently stops skipping anything.
HOST_X86_ONLY = {
    "test_cache_keys_build.py": "builds the self-hosted compiler with hs.py cc and "
                                "runs it: that compiler is an x86-64 ELF",
    "test_console_buffer.py": "runs the x64 backend and the pinned seed, so it "
                              "executes x86-64 binaries; on another host its 120s "
                              "leg times out before it can say so",
    "test_hosted_seed.py": "runs the pinned seed and the Python-free bootstrap that "
                           "executes it: the seed is an x86-64 ELF, so off x86-64 "
                           "there is nothing to audit",
}


def host_is_x86_64():
    return platform.machine().lower() in ("x86_64", "amd64")


_unknown_host_only = [n for n in HOST_X86_ONLY if n not in _registered]
assert not _unknown_host_only, "HOST_X86_ONLY names not discovered: %s" % (_unknown_host_only,)


def target_cannot_run(text):
    """True when the failure is this host's target, not the code under test.

    Two shapes: a binary the host cannot execute (`Exec format error` - the
    pinned seed, or an artifact an x86-64-target suite just built), and a suite
    that refuses by design off x86-64 (`requires Linux x86-64`). Neither is a
    portability defect, and reporting them as failures is what kept the arm64
    lane permanently red. The caller only asks on a host whose architecture is
    not x86-64, so a real failure cannot be reclassified.
    """
    for line in text.splitlines():
        for marker in HOST_REFUSALS:
            if marker in line:
                return True
    return False


def parse_shard(argv):
    """--shard K/N -> (K, N); None when the flag is absent. Bad values raise."""
    if "--shard" not in argv:
        return None
    i = argv.index("--shard")
    if i + 1 >= len(argv):
        print("--shard needs K/N, for example --shard 1/2", file=sys.stderr)
        raise SystemExit(2)
    raw = argv[i + 1]
    k, _, n = raw.partition("/")
    try:
        k, n = int(k), int(n)
    except ValueError:
        print(f"--shard wants K/N with two numbers, not {raw!r}", file=sys.stderr)
        raise SystemExit(2)
    if n < 1 or k < 1 or k > n:
        print(f"--shard wants 1 <= K <= N with N >= 1, not {raw!r}", file=sys.stderr)
        raise SystemExit(2)
    return k, n


def shard_suites(suites, k, n):
    """The K-th of N interleaved slices of `suites`.

    Interleaving, not contiguous slicing: the pinned QEMU suites sit at the end
    of the discovered order, so slicing would put every slow one in the last
    shard. Every suite lands in exactly one slice, which is the property the
    registration gate asserts.
    """
    return [s for i, s in enumerate(suites) if i % n == k - 1]


def main(argv):
    quick = "--quick" in argv
    only_skipped = "--only-skipped" in argv
    if quick and only_skipped:
        print("--quick and --only-skipped select nothing between them", file=sys.stderr)
        return 2
    shard = parse_shard(argv)
    failed = []
    ran = 0
    seed_why = seed_blocker()
    seed_skipped = []
    host_skipped = []
    # the slice is taken over the suites this invocation would run, so the
    # shards partition the gate whatever the other flags select
    selected = [s for s in SUITES
                if not (quick and s[0] in QUICK_SKIP)
                and not (only_skipped and s[0] not in QUICK_SKIP)]
    if shard is not None:
        k, n = shard
        selected = shard_suites(selected, k, n)
        if not selected:
            print(f"--shard {k}/{n} selects none of the {len(SUITES)} suites, "
                  f"which is not a green run", file=sys.stderr)
            return 2
        print(f"shard {k}/{n}: {len(selected)} of the suites this run would "
              f"otherwise have taken, interleaved", flush=True)
    for script, label in selected:
        if quick and script in QUICK_SKIP:
            print(f"skip {script:18s} ({label}) -- quick mode", flush=True)
            continue
        if script in HOST_X86_ONLY and not host_is_x86_64():
            print(f"skip {script:18s} ({label}) -- needs an x86-64 host: "
                  f"{HOST_X86_ONLY[script]}", flush=True)
            host_skipped.append(script)
            continue
        ran += 1
        started = time.monotonic()
        proc = subprocess.Popen([sys.executable, os.path.join(HERE, script)],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, start_new_session=True)
        timed_out = False
        try:
            out, err = proc.communicate(timeout=SUITE_TIMEOUT)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:
                proc.kill()
            out, err = proc.communicate()
        elapsed = time.monotonic() - started
        rc = 124 if timed_out else proc.returncode
        last = [ln for ln in out.strip().split("\n") if ln][-1:]
        summary = last[0] if last else f"exit {rc}"
        if timed_out:
            print(f"TIMEOUT {script:15s} ({label}): killed its process group after {SUITE_TIMEOUT}s [{elapsed:.1f}s]", flush=True)
        else:
            mark = "ok  " if rc == 0 else "FAIL"
            print(f"{mark} {script:18s} ({label}): {summary} [{elapsed:.1f}s]", flush=True)
        if rc != 0 and seed_why and target_cannot_run(out + err):
            # a suite whose only problem is that the pinned x86-64 seed cannot
            # execute here is not a portability defect: name it, count it, and
            # keep the real failures visible
            print(f"skip {script:18s} ({label}) -- builds a binary this host cannot run: "
                  f"{seed_why} [{elapsed:.1f}s]", flush=True)
            seed_skipped.append(script)
            continue
        if rc != 0:
            failed.append(script)
            # failure lines first: the tail of a long suite can hide them
            fl = [ln for ln in out.split("\n") if ln.startswith("FAIL")]
            if fl:
                print("\n".join(x[:1500] for x in fl[:30]), flush=True)
            print(out[-4000:], flush=True)
            print(err[-2000:], flush=True)
    if seed_skipped:
        # the fraction that ran is the point: a skip-heavy green on this host
        # says nothing about the suites the seed would have driven
        tested = ran - len(seed_skipped)
        print(f"\n{len(seed_skipped)} suite(s) skipped, {tested} of {len(SUITES)} ran on this host"
              f"{' (quick mode)' if quick else ''}: smoke test, not coverage -- "
              f"builds a binary this host cannot run ({seed_why})", flush=True)
    if host_skipped:
        print(f"{len(host_skipped)} suite(s) skipped: need an x86-64 host "
              f"({', '.join(host_skipped)})", flush=True)
    if failed:
        print(f"\n{len(failed)} suite(s) failed: {', '.join(failed)}", flush=True)
        return 1
    if shard is not None:
        print(f"\nall suites passed in shard {shard[0]}/{shard[1]} "
              f"({ran} suite(s)); the other shards are separate jobs", flush=True)
    else:
        print("\nall suites passed", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
