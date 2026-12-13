#!/usr/bin/env python3
"""The working directory survives the shell respawn (B40), over QEMU sendkeys.

`run` is one-shot by design: the exec'd program replaces the shell, and when
it exits the kernel starts a fresh shell. Until B40 that fresh shell started
at `/`, so `cd /d` followed by `run /bin/hi` silently dropped the reader back
at the root. The kernel now keeps the shell's working directory itself (a
`SYS_GETCWD`/`SYS_SETCWD` pair over a kernel global), the shell reads it at
startup and writes it on every successful `cd`, so the session continues in
the same directory after a respawn.

Parts:
  keep  cd into a directory, run a program, and `pwd` after the respawn still
        reports that directory
  boot  a fresh boot still starts at `/`, so the state is not sticky across
        machines or images
  gone  a remembered directory that is removed before the respawn falls back
        to `/` instead of handing the fresh shell a dead path

Typed keys are not echoed to the serial log, so every expectation is an exact
non-blank output line.
"""
import os, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd

# (typed line, wait substring, exact output line)
KEEP_STEPS = [
    ('mkdir /d', 'sh> ', None),
    ('cd /d', 'sh> ', None),
    ('pwd', '/d', '/d'),
    ('run /bin/hi', 'program exit /bin/hi 0', 'program exit /bin/hi 0'),
    ('pwd', '/d', '/d'),
]
BOOT_STEPS = [
    ('pwd', '/', '/'),
]
GONE_STEPS = [
    ('mkdir /d', 'sh> ', None),
    ('cd /d', 'sh> ', None),
    ('rm -r /d', 'removed /d', 'removed /d'),
    ('exit', 'shell exit 0', 'shell exit 0'),
    ('pwd', '/', '/'),
]
PARTS = {'keep': KEEP_STEPS, 'boot': BOOT_STEPS, 'gone': GONE_STEPS}


def run(ir, part):
    with tempfile.TemporaryDirectory(prefix='shellcwd-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); _, kernel_usb, uush, hi = sb.build(d, ir)
        iso = sb.package_iso(d, kernel_usb, uush, hi)
        chosen = PARTS[part]
        steps = [(c, e) for c, e, _ in chosen] + [('exit', 'shell exit 0')]
        text = sd.boot(d, sb.USB_INPUT + ['-cdrom', str(iso), '-boot', 'd'], steps, 'cwd')
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        wants = [x for _, _, x in chosen if x]
        it = iter(lines)
        for want in wants:
            assert any(l == want for l in it), (want, text[-2000:])
        assert not any(l.startswith('unknown command') for l in lines), text[-2000:]
        assert 'EXC ' not in text
        ev = os.environ.get('HS_SHELL_CWD_EVIDENCE')
        if ev:
            dest = Path(ev)/('ir' if ir else 'ast')/part; dest.mkdir(parents=True, exist_ok=True)
            for n in ('cwd.ppm', 'serial', 'qemu.stderr'): shutil.copyfile(d/n, dest/n)
    print('ok shell cwd', 'ir' if ir else 'ast', part)


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    parts = list(PARTS)
    if '--steps' in sys.argv: parts = [sys.argv[sys.argv.index('--steps')+1]]
    for ir in backends:
        for part in parts: run(ir, part)
    print(f'{len(backends)*len(parts)}/{len(backends)*len(parts)} shell cwd gates')
