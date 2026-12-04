#!/usr/bin/env python3
"""echo double-quote grouping (B27 step 2), typed over QEMU sendkeys.

Boots the USB-keyboard shell image (kshellusb, no PS/2 reads) on the
qemu-xhci device shape of test_shell_boot and types `echo` lines with
double quotes through the shift path added by test_shell_shift. echo
treats text between double quotes as one argument and drops the quotes;
an unterminated quote takes the rest of the line. Typed keys are not
echoed to the serial log, so each expectation is asserted against the
program output. Substring waits alone cannot tell `"hello world"` from
`hello world`, so the final checks also demand exact non-blank output
lines and reject any surviving quote byte in those lines. Quoting is an
echo behavior only: the other commands still split their arguments on
spaces. Quoting composes with echo redirection (B25 step 2): a `>` inside
quotes stays text (`echo "a > b"` prints `a > b`), while a quoted word
before a standalone `>` is written whole (`echo "x y" > /qq` then
`cat /qq` shows `x y`).
"""
import os, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd

sd.KEYMAP['"'] = 'shift-apostrophe'
sd.KEYMAP['>'] = 'shift-dot'

SCRIPT = [
    ('echo "hello world"', 'hello world'),
    ('echo a "b c" d', 'a b c d'),
    ('echo q""w', 'qw'),
    ('echo "unterminated', 'unterminated'),
    ('echo "a > b"', 'a > b'),
    ('echo "x y" > /qq', 'sh> '),
    ('cat /qq', 'x y'),
    ('exit', 'shell exit 0'),
]

LINES = ['hello world', 'a b c d', 'qw', 'unterminated', 'a > b', 'x y']


def run(ir):
    with tempfile.TemporaryDirectory(prefix='shellquote-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); _, kernel_usb, uush, hi = sb.build(d, ir)
        iso = sb.package_iso(d, kernel_usb, uush, hi)
        steps = [(c, e) for c, e in SCRIPT]
        text = sd.boot(d, sb.USB_INPUT + ['-cdrom', str(iso), '-boot', 'd'], steps, 'quote')
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        for want in LINES:
            assert want in lines, (want, text[-1500:])
        assert '"' not in ''.join(LINES), 'expectations must not contain quotes'
        quoted = [l for l in lines if '"' in l]
        assert not quoted, ('quote byte leaked into output', quoted, text[-1500:])
        assert text.count('hello world') == 1, text[-1500:]
        assert 'EXC ' not in text
        ev = os.environ.get('HS_SHELL_QUOTE_EVIDENCE')
        if ev:
            dest = Path(ev)/('ir' if ir else 'ast'); dest.mkdir(parents=True, exist_ok=True)
            for n in ('quote.ppm', 'serial', 'qemu.stderr'): shutil.copyfile(d/n, dest/n)
    print('ok shell quote', 'ir' if ir else 'ast')


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    for ir in backends: run(ir)
    print(f'{len(backends)}/{len(backends)} shell quote gates')
