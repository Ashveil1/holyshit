#!/usr/bin/env python3
"""PS/2 keyboard Shift (language lane, x64gen.py kbdmap_), over QEMU sendkeys.

Boots the default PS/2 shell image (kshell, BIOS El Torito ISO) and types
uppercase letters and the shifted keys through `echo`, which prints its
arguments back on the serial log (typed keys are not echoed there). Left and
right Shift both work; Shift does not stick once released; unshifted input is
unchanged, including the keys that stay unmapped on PS/2 (= [ ] \\ ; ' `).
QEMU-only: no hardware claims.
"""
import shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd

SHIFTED = {'>': 'dot', '<': 'comma', '|': 'backslash', '!': '1', '@': '2', '#': '3',
           '$': '4', '%': '5', '^': '6', '&': '7', '*': '8', '(': '9', ')': '0',
           '_': 'minus', '+': 'equal', ':': 'semicolon', '?': 'slash', '"': 'apostrophe',
           '~': 'grave_accent', '{': 'bracket_left', '}': 'bracket_right'}
for c, k in SHIFTED.items(): sd.KEYMAP[c] = 'shift-' + k
for c in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ': sd.KEYMAP[c] = 'shift-' + c.lower()
for c in 'RT': sd.KEYMAP[c] = 'shift_r-' + c.lower()  # right Shift
for c, k in {',': 'comma', '=': 'equal', '[': 'bracket_left', ']': 'bracket_right', '\\': 'backslash',
             ';': 'semicolon', "'": 'apostrophe', '`': 'grave_accent'}.items():
    sd.KEYMAP[c] = k

SCRIPT = [
    ('echo Hello World', 'Hello World'),
    ('echo a>b|c<d', 'a>b|c<d'),
    ('echo !@#$%^&*()', '!@#$%^&*()'),
    ('echo "_+:?" "~{}"', '_+:? ~{}'),  # echo strips double quotes (B27 step 2): a balanced pair
    ('echo QWERTYUIOPASDFGHJKLZXCVBNM', 'QWERTYUIOPASDFGHJKLZXCVBNM'),
    ('echo Right Tab', 'Right Tab'),
    ('echo abc 123 -./,', 'abc 123 -./,'),
    ('echo p=q[r]s;t', 'pqrst'),  # unshifted = [ ] ; stay unmapped on PS/2
    ('echo xyz', 'xyz'),
    ('exit', 'shell exit 0'),
]


def run(ir):
    with tempfile.TemporaryDirectory(prefix='ps2shift-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); kernel, _, uush, hi = sb.build(d, ir)
        iso = sb.package_iso(d, kernel, uush, hi)
        text = sd.boot(d, ['-cdrom', str(iso)], SCRIPT, 'ps2shift')
        assert 'XYZ' not in text and 'Xyz' not in text, text[-1500:]
        assert text.count('Hello World') == 1, text[-1500:]
        assert 'p=q' not in text, text[-1500:]
        assert 'EXC ' not in text
    print('ok ps2 shift', 'ir' if ir else 'ast')


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    for ir in backends: run(ir)
    print(f'{len(backends)}/{len(backends)} ps2 shift gates')
