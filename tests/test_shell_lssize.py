#!/usr/bin/env python3
"""`ls -l` shows each file's size (B38), over QEMU sendkeys.

Boots the USB-keyboard shell image (kshellusb) and types a session that
writes a five-byte file and asks for a long listing:

  ls -l [DIR]   one entry per line: `SIZE NAME` for a file (bytes, from the
                VFS) and `- NAME/` for a directory, since the VFS has no mode
                bits to show anything else
  ls [DIR]      unchanged: bare names, directories marked with a trailing
                slash and no size

A path that is not a directory is refused by name, `ls: no such dir PATH`, the
form B43 gave every listing failure. Typed keys are not echoed to the serial
log, so every expectation is an exact non-blank output line. Before B38 `ls -l /` treated `-l` as a path and printed `no such dir`,
and the shell had no way to show a file's size at all.
"""
import os, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd

# (typed line, wait substring, exact output line)
SIZE_STEPS = [
    ('write /f abcde', 'sh> ', None),
    ('ls -l /', '5 f', '5 f'),
    ('ls -l /nope', 'no such dir', 'ls: no such dir /nope'),
    ('ls /', 'bin/', 'bin/'),
]
PARTS = {'size': SIZE_STEPS}


def run(ir, part):
    with tempfile.TemporaryDirectory(prefix='shellsize-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); _, kernel_usb, uush, hi = sb.build(d, ir)
        iso = sb.package_iso(d, kernel_usb, uush, hi)
        chosen = PARTS[part]
        steps = [(c, e) for c, e, _ in chosen] + [('exit', 'shell exit 0')]
        text = sd.boot(d, sb.USB_INPUT + ['-cdrom', str(iso), '-boot', 'd'], steps, 'size')
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        wants = [x for _, _, x in chosen if x]
        it = iter(lines)
        for want in wants:
            assert any(l == want for l in it), (want, text[-2000:])
        # the long listing carries a size for the file and a dash for the dir
        assert lines.count('5 f') == 1, (lines.count('5 f'), text[-2000:])
        assert '- bin/' in lines, text[-2000:]
        assert '- etc/' in lines, text[-2000:]
        # the plain listing is unchanged: bare names, no size column
        assert 'bin/' in lines, text[-2000:]
        assert not any(l.startswith('5 ') for l in lines[lines.index('bin/'):]), text[-2000:]
        assert not any(l.startswith('unknown command') for l in lines), text[-2000:]
        assert 'EXC ' not in text
        ev = os.environ.get('HS_SHELL_SIZE_EVIDENCE')
        if ev:
            dest = Path(ev)/('ir' if ir else 'ast'); dest.mkdir(parents=True, exist_ok=True)
            for n in ('size.ppm', 'serial', 'qemu.stderr'): shutil.copyfile(d/n, dest/n)
    print('ok shell lssize', 'ir' if ir else 'ast', part)


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    parts = list(PARTS)
    if '--steps' in sys.argv: parts = [sys.argv[sys.argv.index('--steps')+1]]
    for ir in backends:
        for part in parts: run(ir, part)
    print(f'{len(backends)*len(parts)}/{len(backends)*len(parts)} shell lssize gates')
