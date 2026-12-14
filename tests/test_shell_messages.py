#!/usr/bin/env python3
"""The shell's messages name what happened (B43), over QEMU sendkeys.

An audit of the shell as a user would drive it found four kinds of message
that made the tool harder to trust than it needed to be, all fixed here:

  help CMD     prints that command's usage line instead of the whole list
  ls -a        an unknown option is refused by name, not looked up as a path
  ls /nodir    the failure names the path it could not list
  mkdir A B    every argument is made, and each one is reported, so a second
               directory cannot be dropped silently
  write FILE   reports `wrote FILE` like every other mutating command
  cat DIR      says the path is a directory instead of calling it a missing file

Typed keys are not echoed to the serial log, so every expectation is an exact
non-blank output line.
"""
import os, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd

# (typed line, wait substring, exact output line)
STEPS = [
    ('help write', 'write FILE TEXT...', 'write FILE TEXT... - replace FILE with TEXT'),
    ('help nosuch', 'help: no such command nosuch', 'help: no such command nosuch'),
    ('ls -a', 'ls: unknown option -a', 'ls: unknown option -a'),
    ('ls /nodir', 'ls: no such dir /nodir', 'ls: no such dir /nodir'),
    ('mkdir /a /b', 'made /a', 'made /a'),
    ('ls /', 'b/', 'b/'),
    ('write /f abc', 'wrote /f', 'wrote /f'),
    ('cat /a', 'cat: is a directory /a', 'cat: is a directory /a'),
    ('cat /nope', 'no such file /nope', 'no such file /nope'),
]


def run(ir):
    with tempfile.TemporaryDirectory(prefix='shellmsg-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); _, kernel_usb, uush, hi = sb.build(d, ir)
        iso = sb.package_iso(d, kernel_usb, uush, hi)
        steps = list(STEPS) + [('exit', 'shell exit 0')]
        text = sd.boot(d, sb.USB_INPUT + ['-cdrom', str(iso), '-boot', 'd'], steps, 'messages')
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        it = iter(lines)
        for want in [x for _, _, x in STEPS]:
            assert any(l == want for l in it), (want, text[-2000:])
        # both directories exist, so neither argument was dropped
        assert 'made /a' in lines and 'made /b' in lines, (lines, text[-2000:])
        assert not any(l.startswith('unknown command') for l in lines), text[-2000:]
        assert 'EXC ' not in text
        ev = os.environ.get('HS_SHELL_MESSAGES_EVIDENCE')
        if ev:
            dest = Path(ev)/('ir' if ir else 'ast'); dest.mkdir(parents=True, exist_ok=True)
            for n in ('messages.ppm', 'serial', 'qemu.stderr'): shutil.copyfile(d/n, dest/n)
    print('ok shell messages', 'ir' if ir else 'ast')


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    for ir in backends: run(ir)
    print(f'{len(backends)}/{len(backends)} shell messages gates')
