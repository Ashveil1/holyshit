#!/usr/bin/env python3
"""USB keyboard Shift support (B25 step 1), typed over QEMU sendkeys.

Boots the USB-keyboard shell image (kshellusb, no PS/2 reads) on the
qemu-xhci device shape of test_shell_boot and types uppercase letters,
shifted digit-row symbols and the shifted punctuation keys, including
> < and |, through `echo`, which prints its arguments back on the serial
log (typed keys are not echoed there). echo strips double quotes (B27
step 2), so the quote key is gated as a balanced pair whose only way to
vanish from the output is shift-apostrophe typing a real quote byte. Also asserts that shift does not
stick after the key is released and that unshifted input is unchanged.
The PS/2 key table (kbdmap_ in x64gen.py) has its own gate, test_ps2_shift.py,
and is not exercised here.
"""
import os, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd

SHIFTED = {'>': 'dot', '<': 'comma', '|': 'backslash', '!': '1', '@': '2', '#': '3',
           '$': '4', '%': '5', '^': '6', '&': '7', '*': '8', '(': '9', ')': '0',
           '_': 'minus', '+': 'equal', ':': 'semicolon', '?': 'slash', '"': 'apostrophe',
           '~': 'grave_accent', '{': 'bracket_left', '}': 'bracket_right'}
PLAIN = {',': 'comma', '=': 'equal', '[': 'bracket_left', ']': 'bracket_right', '\\': 'backslash',
         ';': 'semicolon', "'": 'apostrophe', '`': 'grave_accent'}
for c, k in SHIFTED.items(): sd.KEYMAP[c] = 'shift-' + k
for c, k in PLAIN.items(): sd.KEYMAP[c] = k
for c in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ': sd.KEYMAP[c] = 'shift-' + c.lower()

SCRIPT = [
    ('echo Hello World', 'Hello World'),
    ('echo a>b|c<d', 'a>b|c<d'),
    ('echo !@#$%^&*()', '!@#$%^&*()'),
    ('echo "_+:?" "~{}"', '_+:? ~{}'),
    ("echo =[];'`\\", "=[];'`\\"),
    ('echo abc 123 -./,', 'abc 123 -./,'),
    ('echo QWERTYUIOPASDFGHJKLZXCVBNM', 'QWERTYUIOPASDFGHJKLZXCVBNM'),
    ('echo xyz', 'xyz'),
    ('exit', 'shell exit 0'),
]


def run(ir):
    with tempfile.TemporaryDirectory(prefix='shellshift-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); _, kernel_usb, uush, hi = sb.build(d, ir)
        iso = sb.package_iso(d, kernel_usb, uush, hi)
        steps = [(c, e) for c, e in SCRIPT]
        text = sd.boot(d, sb.USB_INPUT + ['-cdrom', str(iso), '-boot', 'd'], steps, 'shift')
        assert 'XYZ' not in text and 'Xyz' not in text, text[-1500:]
        assert text.count('Hello World') == 1, text[-1500:]
        assert 'EXC ' not in text
        ev = os.environ.get('HS_SHELL_SHIFT_EVIDENCE')
        if ev:
            dest = Path(ev)/('ir' if ir else 'ast'); dest.mkdir(parents=True, exist_ok=True)
            for n in ('shift.ppm', 'serial', 'qemu.stderr'): shutil.copyfile(d/n, dest/n)
    print('ok shell shift', 'ir' if ir else 'ast')


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    for ir in backends: run(ir)
    print(f'{len(backends)}/{len(backends)} shell shift gates')
