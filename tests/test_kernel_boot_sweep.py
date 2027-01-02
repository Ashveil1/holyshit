#!/usr/bin/env python3
"""Every test kernel boots: the sweep that closes "compiled but never booted".

A kernel that only a build touches has had its syntax checked and nothing else. Four failures in one day came from exactly that: a wall test that
read the wrong syscall after a renumber, a compositor clamp that put windows off
screen, a menu whose labels were invisible in a composed frame, and a resize
suite that indexed a null body surface. Every one of them built cleanly, and
every one of them needed a boot to say so.

So this suite boots every kernel/*test*.holy, on one backend, and asserts the
little that a boot can assert without inventing a contract per kernel: the
image builds, the guest writes something, and nothing it writes is an abort
marker. It does not judge what the guest said - each kernel's own suite does
that - it only refuses to let a test kernel sit unrun.

The set is the *test* kernels on purpose. The rest of kernel/ is libraries
(kchrome, kcomp, kheap, kmb: no entry point, nothing to print), demos that need
a Multiboot2 framebuffer or a GUI module, and the uu* ring-3 programs that a
suite links into a ramdisk. Booting those says nothing about whether they work,
and a sweep that fails on them teaches people to ignore it.

Failures name the kernel and the line it aborted on, because a sweep that says
"one of 124 failed" is a sweep the next person re-runs instead of reading.
"""
from pathlib import Path
import contextlib, io, os, sys, tempfile, time
import qemu_launch as ql
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from x64gen import build_xkernel
qemu = ql.binary()
ql.skip_or_fail('kernel boot sweep')
os.environ.setdefault('HSPATH', f'{ROOT}:{ROOT}/kernel')

ABORT_MARKERS = ('error: ', 'oom want ', 'panic: ', 'type error')
# The test kernels: the ones written to run on their own, assert, and print.
TEST_KERNEL = 'test'
# A test kernel that cannot boot from -kernel alone because it needs a ramdisk,
# a module or an injected device. Each entry says what it needs and which suite
# provides it, so the exclusion is a statement about the kernel, not a way to
# make the sweep green.
NEEDS_A_HARNESS = {
    'kmousetest.holy': 'test_mouse_syscalls.py boots it with /bin/uumouse in a ramdisk',
    'kushtest.holy': 'test_klink.py boots it with the shell ELF in a ramdisk',
    'kwinetest.holy': 'test_winevents.py boots it with a ring-3 app in a ramdisk',
    'kwinktest.holy': 'test_winkeys.py boots it with a ring-3 app in a ramdisk',
    'kwinprtest.holy': 'test_winpresent.py boots it with a ring-3 app in a ramdisk',
    'kwinptest.holy': 'test_winpaint.py boots it with /bin/uupaint in a ramdisk',
    'kwinscaletest.holy': 'test_winscale.py boots it with a ring-3 app in a ramdisk',
    'kwinttest.holy': 'test_wintext.py boots it with a ring-3 app in a ramdisk',
}
# How long a guest gets to say something, and how long it gets after its first
# word to abort. Both are generous: a kernel that takes a second to reach its
# first print is normal, and a sweep that fails on a slow runner is a sweep
# someone turns off.
SAY_SOMETHING = 12.0
SETTLE = 0.4



def kernels():
    return [p for p in sorted((ROOT / 'kernel').glob('*.holy'))
            if TEST_KERNEL in p.name]


def aborted(text):
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(ABORT_MARKERS) or ' oom want ' in stripped:
            return stripped
    return None


def boot(path, work):
    """None when the kernel booted and said something sane, else the reason."""
    image = work / (path.stem + '.elf')
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = build_xkernel(str(path), str(image), ir_backend=True)
    except Exception as e:                                   # a build that raises
        return 'does not build: %s' % e
    if rc:
        return 'does not build: rc %s' % rc
    serial = work / (path.stem + '.serial')
    p = ql.launch(['-kernel', str(image), '-serial', 'file:%s' % serial,
                   '-display', 'none', '-nic', 'none'],
                  serial=serial, label=str(work / path.stem))
    try:
        end = time.monotonic() + SAY_SOMETHING
        first = None
        while time.monotonic() < end:
            text = serial.read_text(errors='replace') if serial.exists() else ''
            why = aborted(text)
            if why:
                return 'aborted: %s' % why
            if text.strip():
                if first is None:
                    first = time.monotonic()
                elif time.monotonic() - first > SETTLE:
                    return None
            if p.poll() is not None:
                if not text.strip():
                    return 'exited without writing a byte: %s' % p.why()
                return None
            time.sleep(0.02)
        text = serial.read_text(errors='replace') if serial.exists() else ''
        why = aborted(text)
        if why:
            return 'aborted: %s' % why
        if not text.strip():
            return 'wrote nothing in %.0fs' % SAY_SOMETHING
        return None
    finally:
        p.stop()


def main():
    names = kernels()
    assert names, 'no kernel/*.holy found, which is not a green sweep'
    missing = sorted(n for n in NEEDS_A_HARNESS if not (ROOT / 'kernel' / n).is_file())
    assert not missing, 'NEEDS_A_HARNESS names that are not on disk: %s' % ', '.join(missing)
    todo = [p for p in names if p.name not in NEEDS_A_HARNESS]
    failures = []
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        for path in todo:
            reason = boot(path, work)
            if reason:
                failures.append('kernel/%s: %s' % (path.name, reason))
    if failures:
        raise AssertionError(
            'these kernels did not boot cleanly (each one built, so only a boot '
            'could say this):\n  ' + '\n  '.join(failures))
    print('ok %d test kernels boot on one backend, each naming no abort marker'
          % len(todo))
    for name in sorted(NEEDS_A_HARNESS):
        print('skip %s: needs a harness (%s)' % (name, NEEDS_A_HARNESS[name]))


if __name__ == '__main__':
    main()
