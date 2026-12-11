#!/usr/bin/env python3
"""Removing trees in the shell (B35), over QEMU sendkeys.

Boots the USB-keyboard shell image (kshellusb) and types sessions that remove
files and directories:

  rm PATH        removes one file; a directory is refused as
                 `rm: is a directory PATH` (no silent tree removal), a path
                 that is not there as `rm: no such file PATH`, and a success
                 prints `removed PATH`
  rm -r PATH     removes a tree bottom-up: children first, the directory last,
                 so a non-empty directory is never handed to unlink. A tree
                 deeper than the shell's walk limit is refused whole with
                 `rm: too deep PATH` and nothing is removed

Typed keys are not echoed to the serial log, so every expectation is an exact
non-blank output line. Before B35 `rm` had no -r, a directory printed the
generic `rm failed`, and a missing path printed `rm failed` too.
"""
import os, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd

# (typed line, wait substring, exact output line)
RM_STEPS = [
    ('mkdir /a/s', 'sh> ', None),
    ('write /a/s/f x', 'sh> ', None),
    ('rm /a', 'rm: is a directory /a', 'rm: is a directory /a'),
    ('cat /a/s/f', 'x', 'x'),
    ('rm -r /a', 'removed /a', 'removed /a'),
    ('rm /a', 'rm: no such file /a', 'rm: no such file /a'),
]
DEEP_STEPS = [
    ('mkdir /a/b/c/d/e/f/g', 'sh> ', None),
    ('rm -r /a', 'rm: too deep /a', 'rm: too deep /a'),
    ('ls /a', 'b/', 'b/'),
]
# --steps rm|deep runs one subset; each part is self-contained so one QEMU
# boot stays inside two minutes on pure TCG. CI runs the default (both).
PARTS = {'rm': RM_STEPS, 'deep': DEEP_STEPS}


def run(ir, part):
    with tempfile.TemporaryDirectory(prefix='shellrm-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); _, kernel_usb, uush, hi = sb.build(d, ir)
        iso = sb.package_iso(d, kernel_usb, uush, hi)
        chosen = PARTS[part]
        steps = [(c, e) for c, e, _ in chosen] + [('exit', 'shell exit 0')]
        text = sd.boot(d, sb.USB_INPUT + ['-cdrom', str(iso), '-boot', 'd'], steps, 'rm')
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        wants = [x for _, _, x in chosen if x]
        # exact ordered subsequence of the non-blank output lines
        it = iter(lines)
        for want in wants:
            assert any(l == want for l in it), (want, text[-2000:])
        assert not any(l.startswith('unknown command') for l in lines), text[-2000:]
        assert not any(l.startswith('usage:') for l in lines), text[-2000:]
        assert 'EXC ' not in text
        ev = os.environ.get('HS_SHELL_RM_EVIDENCE')
        if ev:
            dest = Path(ev)/('ir' if ir else 'ast')/part; dest.mkdir(parents=True, exist_ok=True)
            for n in ('rm.ppm', 'serial', 'qemu.stderr'): shutil.copyfile(d/n, dest/n)
    print('ok shell rm', 'ir' if ir else 'ast', part)


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    parts = list(PARTS)
    if '--steps' in sys.argv: parts = [sys.argv[sys.argv.index('--steps')+1]]
    for ir in backends:
        for part in parts: run(ir, part)
    print(f'{len(backends)*len(parts)}/{len(backends)*len(parts)} shell rm gates')
