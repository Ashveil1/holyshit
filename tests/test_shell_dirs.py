#!/usr/bin/env python3
"""Directory operations in the shell (B34), over QEMU sendkeys.

Boots the USB-keyboard shell image (kshellusb) and types sessions that use a
directory as a copy or move operand:

  cp SRC DST     when DST is an existing directory, the target is DST/basename
                 of SRC (and a target that already exists is still refused)
  cp -r SRC DST  copies a whole tree (files and nested directories) into a new
                 DST; without -r a directory source is refused
  mv SRC DST     a directory source is copied, the copy is checked against the
                 source, and only then is the source removed bottom-up; a
                 directory DST takes SRC as DST/basename

Nothing here overwrites: an existing DST (file or directory) is refused and
nothing changes. Typed keys are not echoed to the serial log, so every
expectation is an exact non-blank output line. Before B34 `cp -r` printed the
usage line, `cp` into a directory printed `cp: destination exists`, and `mv`
refused every directory source with `mv: cannot read`.
"""
import os, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd

# (typed line, wait substring, exact output line)
CP_STEPS = [
    ('mkdir /a', 'sh> ', None),
    ('write /a/f one', 'sh> ', None),
    ('mkdir /c', 'sh> ', None),
    ('cp /a /b', 'cp: is a directory /a', 'cp: is a directory /a'),
    ('cp /a/f /c', 'copied /a/f to /c/f', 'copied /a/f to /c/f'),
    ('cat /c/f', 'one', 'one'),
    ('cp /a/f /c', 'cp: destination exists /c/f', 'cp: destination exists /c/f'),
]
CPR_STEPS = [
    ('mkdir /a/s', 'sh> ', None),
    ('write /a/s/f two', 'sh> ', None),
    ('cp -r /a /b', 'copied /a to /b', 'copied /a to /b'),
    ('cat /b/s/f', 'two', 'two'),
    # /b exists by now, so the tree lands as /b/a (the directory-destination
    # rule); the no-overwrite rule is what refuses an existing final path
    ('cp -r /a /b/a', 'copied /a to /b/a', 'copied /a to /b/a'),
    # /b/a exists now, so /b as the destination resolves to it and is refused
    ('cp -r /a /b', 'cp: destination exists /b/a', 'cp: destination exists /b/a'),
]
MV_STEPS = [
    ('mkdir /a/s', 'sh> ', None),
    ('write /a/s/f two', 'sh> ', None),
    ('mv /a /b', 'moved /a to /b', 'moved /a to /b'),
    ('cat /b/s/f', 'two', 'two'),
    ('cat /a/s/f', 'no such file /a/s/f', 'no such file /a/s/f'),
    ('mkdir /c', 'sh> ', None),
    ('mv /b /c', 'moved /b to /c/b', 'moved /b to /c/b'),
]
# --steps cp|cpr|mv runs one subset; each part is self-contained so one QEMU
# boot stays inside two minutes on pure TCG. CI runs the default (all three).
PARTS = {'cp': CP_STEPS, 'cpr': CPR_STEPS, 'mv': MV_STEPS}


def run(ir, part):
    with tempfile.TemporaryDirectory(prefix='shelldir-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); _, kernel_usb, uush, hi = sb.build(d, ir)
        iso = sb.package_iso(d, kernel_usb, uush, hi)
        chosen = PARTS[part]
        steps = [(c, e) for c, e, _ in chosen] + [('exit', 'shell exit 0')]
        text = sd.boot(d, sb.USB_INPUT + ['-cdrom', str(iso), '-boot', 'd'], steps, 'dirs')
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        wants = [x for _, _, x in chosen if x]
        # exact ordered subsequence of the non-blank output lines
        it = iter(lines)
        for want in wants:
            assert any(l == want for l in it), (want, text[-2000:])
        assert not any(l.startswith('unknown command') for l in lines), text[-2000:]
        assert not any(l.startswith('usage:') for l in lines), text[-2000:]
        assert 'EXC ' not in text
        ev = os.environ.get('HS_SHELL_DIRS_EVIDENCE')
        if ev:
            dest = Path(ev)/('ir' if ir else 'ast')/part; dest.mkdir(parents=True, exist_ok=True)
            for n in ('dirs.ppm', 'serial', 'qemu.stderr'): shutil.copyfile(d/n, dest/n)
    print('ok shell dirs', 'ir' if ir else 'ast', part)


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    parts = list(PARTS)
    if '--steps' in sys.argv: parts = [sys.argv[sys.argv.index('--steps')+1]]
    for ir in backends:
        for part in parts: run(ir, part)
    print(f'{len(backends)*len(parts)}/{len(backends)*len(parts)} shell dirs gates')
