#!/usr/bin/env python3
"""Every kernel image boots: the sweep that closes "compiled but never booted".

A kernel/*.holy that only a build touches has had its syntax checked and
nothing else. Four failures in one day came from exactly that: a wall test that
read the wrong syscall after a renumber, a compositor clamp that put windows off
screen, a menu whose labels were invisible in a composed frame, and a resize
suite that indexed a null body surface. Every one of them built cleanly, and
every one of them needed a boot to say so.

So this suite boots them all, on one backend, and asserts the little that a
boot can assert without inventing a contract per kernel: the image builds, the
guest writes something, and nothing it writes is an abort marker. It does not
judge what the guest said - each kernel's own suite does that - it only refuses
to let a kernel sit unrun.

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
# Ring-3 programs, not kernel images: a suite links each into a ramdisk and
# boots it from there, so there is nothing to boot here and nothing this sweep
# could say about them.
NOT_A_KERNEL = ('uu',)
# How long a guest gets to say something, and how long it gets after its first
# word to abort. Both are generous: a kernel that takes a second to reach its
# first print is normal, and a sweep that fails on a slow runner is a sweep
# someone turns off.
SAY_SOMETHING = 20.0
SETTLE = 0.4
# Kernels that cannot boot from -kernel alone because they are built to run
# from a ramdisk a suite assembles. Listed by name with the suite that owns
# them, so an entry that stops being needed is visible rather than inherited.
NEEDS_RAMDISK = {}


def kernels():
    out = []
    for path in sorted((ROOT / 'kernel').glob('*.holy')):
        if path.name.startswith(NOT_A_KERNEL):
            continue
        out.append(path)
    return out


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
    missing = sorted(n for n in NEEDS_RAMDISK if not (ROOT / 'kernel' / n).is_file())
    assert not missing, 'NEEDS_RAMDISK names that are not on disk: %s' % ', '.join(missing)
    todo = [p for p in names if p.name not in NEEDS_RAMDISK]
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
    print('ok %d kernel images boot on one backend, each naming no abort marker'
          % len(todo))
    if NEEDS_RAMDISK:
        print('skip %d kernel(s) that a suite boots from its own ramdisk: %s'
              % (len(NEEDS_RAMDISK), ', '.join(sorted(NEEDS_RAMDISK))))


if __name__ == '__main__':
    main()
