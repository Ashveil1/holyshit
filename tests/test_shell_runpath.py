#!/usr/bin/env python3
"""Bare program names in `run`, and `ls` directory markers (B33), over QEMU sendkeys.

Boots the USB-keyboard shell image (kshellusb) and types a session that
starts a program by its bare name: `run hi` with no slash and no file in the
working directory reaches /bin/hi, and the kernel's exit line names the path
it actually exec'd, so the lookup is proven by the output rather than by the
absence of an error. A file of the same name in the working directory still
wins (the cwd-relative path is tried first, and a file that is not a program
fails there), a name with no file anywhere fails with `exec failed`, and a
path word with a slash is still only a path. `ls` marks directories with a
trailing slash and leaves files bare.

Typed keys are not echoed to the serial log, so every expectation is an exact
non-blank output line. Before B33 `run hi` printed `exec failed` and `ls /`
printed `bin` with no marker.
"""
import os, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd

# (typed line, wait substring, exact output line)
RUN_STEPS = [
    ('run hi', 'program exit /bin/hi 0', 'program exit /bin/hi 0'),
    ('write /hi text', 'sh> ', None),
    ('run hi', 'exec failed', 'exec failed'),
    ('rm /hi', 'sh> ', None),
    ('run nosuch', 'exec failed', 'exec failed'),
    ('run bin/hi', 'program exit /bin/hi 0', 'program exit /bin/hi 0'),
]
LS_STEPS = [
    ('ls /', 'bin/', 'bin/'),
    ('ls /etc', 'config', 'config'),
    ('mkdir /d', 'sh> ', None),
    ('ls /', 'd/', 'd/'),
]
# --steps run|ls runs one subset; each part is self-contained so one QEMU
# boot stays inside two minutes on pure TCG. CI runs the default (both).
PARTS = {'run': RUN_STEPS, 'ls': LS_STEPS}


def run(ir, part):
    with tempfile.TemporaryDirectory(prefix='shellrp-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); _, kernel_usb, uush, hi = sb.build(d, ir)
        iso = sb.package_iso(d, kernel_usb, uush, hi)
        chosen = PARTS[part]
        steps = [(c, e) for c, e, _ in chosen] + [('exit', 'shell exit 0')]
        text = sd.boot(d, sb.USB_INPUT + ['-cdrom', str(iso), '-boot', 'd'], steps, 'runpath')
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        wants = [x for _, _, x in chosen if x]
        # exact ordered subsequence of the non-blank output lines
        it = iter(lines)
        for want in wants:
            assert any(l == want for l in it), (want, text[-2000:])
        if part == 'ls':
            # a directory is marked, a file is not
            assert 'etc/' in lines and 'motd' in lines, text[-2000:]
            assert 'motd/' not in lines and 'hello.txt/' not in lines, text[-2000:]
        assert not any(l.startswith('unknown command') for l in lines), text[-2000:]
        assert 'EXC ' not in text
        ev = os.environ.get('HS_SHELL_RUNPATH_EVIDENCE')
        if ev:
            dest = Path(ev)/('ir' if ir else 'ast'); dest.mkdir(parents=True, exist_ok=True)
            for n in ('runpath.ppm', 'serial', 'qemu.stderr'): shutil.copyfile(d/n, dest/n)
    print('ok shell runpath', 'ir' if ir else 'ast', part)


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    parts = list(PARTS)
    if '--steps' in sys.argv: parts = [sys.argv[sys.argv.index('--steps')+1]]
    for ir in backends:
        for part in parts: run(ir, part)
    print(f'{len(backends)*len(parts)}/{len(backends)*len(parts)} shell runpath gates')
