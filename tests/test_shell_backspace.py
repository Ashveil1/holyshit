#!/usr/bin/env python3
"""Shell line editing with Backspace (B30), typed over QEMU sendkeys.

Backspace at the shell is covered host-side only (test_console_state and
test_lineedit run random models against the console buffer); no QEMU boot
types a wrong key and corrects it. This gate boots the PS/2 shell image
(kshell) and the USB-keyboard shell image (kshellusb, xHCI, no PS/2 reads)
on the shapes of test_shell_boot and, on each, types lines whose correct
output only appears if a real backspace byte reached the console buffer:
a corrected word, a garbage word erased back to an empty line and
retyped, and backspaces at an empty prompt (a no-op that must not eat
the prompt or wedge the line). Typed keys are not echoed to the serial
log, so a stray mistake byte could only show up in program output: the
final checks demand the exact corrected output lines and reject any
'unknown command' line, which is how a dropped backspace would surface.
"""
import os, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd

BS = '\x08'
SCRIPT = [
    ('echo foor' + BS + 'bar', 'foobar'),
    ('xyzzy' + BS * 5 + 'echo plugh', 'plugh'),
    (BS * 2 + 'echo over', 'over'),
    ('exit', 'shell exit 0'),
]

LINES = ['foobar', 'plugh', 'over']


def run(ir, shell):
    with tempfile.TemporaryDirectory(prefix='shellbksp-%s-%s-' % (shell, 'ir' if ir else 'ast')) as t:
        d = Path(t); kernel, kernel_usb, uush, hi = sb.build(d, ir)
        if shell == 'usb':
            iso = sb.package_iso(d, kernel_usb, uush, hi)
            args = sb.USB_INPUT + ['-cdrom', str(iso), '-boot', 'd']
        else:
            iso = sb.package_iso(d, kernel, uush, hi)
            args = ['-cdrom', str(iso), '-boot', 'd']
        text = sd.boot(d, args, [(c, e) for c, e in SCRIPT], 'bksp')
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        for want in LINES:
            assert want in lines, (want, text[-1500:])
        assert 'unknown command' not in text, text[-1500:]
        assert 'xyzzy' not in text and 'foor' not in text, text[-1500:]
        assert 'EXC ' not in text
        ev = os.environ.get('HS_SHELL_BACKSPACE_EVIDENCE')
        if ev:
            dest = Path(ev)/('%s-%s' % (shell, 'ir' if ir else 'ast'))
            dest.mkdir(parents=True, exist_ok=True)
            for n in ('bksp.ppm', 'serial', 'qemu.stderr'): shutil.copyfile(d/n, dest/n)
    print('ok shell backspace', shell, 'ir' if ir else 'ast')


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    shells = ('ps2', 'usb')
    if '--shell' in sys.argv: shells = (sys.argv[sys.argv.index('--shell')+1],)
    for ir in backends:
        for shell in shells: run(ir, shell)
    print(f'{len(backends)*len(shells)}/{len(backends)*len(shells)} shell backspace gates')
