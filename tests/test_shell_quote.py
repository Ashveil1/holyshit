#!/usr/bin/env python3
"""Shell-wide double-quote grouping (B27 step 2 echo, B31 all commands), typed over QEMU sendkeys.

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

B31 makes the tokenization shell-wide (main() splits the line with
splitq once), so write/append store quoted text without the quotes and
with inner spacing preserved, and cat/ls/mkdir/rm/cp/mv/edit take paths
with spaces as one argument. `run` re-joins its argument words before
SYS_EXEC, so a quoted multi-word arg does not survive as one argv word;
edit's dot-commands keep plain splitting. The write/append/cat steps
below were first run against master ba89291 and failed exactly as the
oracles say (quotes stored literally, one quoted name split into two
bogus files).

B32 oracle update (deliberate, not a loosening): relative paths now resolve
against the working directory, so the missing-file message for the bare
quoted name `no such` shows the resolved path `/no such` instead of
`no such`. Still exactly one file name with a space, still one line.
"""
import os, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd

sd.KEYMAP['"'] = 'shift-apostrophe'
sd.KEYMAP['>'] = 'shift-dot'

# (typed line, wait substring, exact output line or None)
ECHO_STEPS = [
    ('echo "hello world"', 'hello world', 'hello world'),
    ('echo a "b c" d', 'a b c d', 'a b c d'),
    ('echo q""w', 'qw', 'qw'),
    ('echo "unterminated', 'unterminated', 'unterminated'),
    ('echo "a > b"', 'a > b', 'a > b'),
    ('echo "x y" > /qq', 'sh> ', None),
    ('cat /qq', 'x y', 'x y'),
]
FILE_STEPS = [
    ('write /f "a b"', 'sh> ', None),
    ('cat /f', 'a b', 'a b'),
    ('append /f "c d"', 'sh> ', None),
    ('cat /f', 'c d', 'c d'),
    ('write /g "x  y"', 'sh> ', None),
    ('cat /g', 'x  y', 'x  y'),
    ('cat "no such"', 'no such file /no such', 'no such file /no such'),
]
# --steps echo|files runs one subset (plus exit); default is everything.
# The split keeps a single QEMU boot inside a couple of minutes on pure
# TCG; CI runs the default.
PARTS = {'echo': ECHO_STEPS, 'files': FILE_STEPS}


def run(ir, part=None):
    with tempfile.TemporaryDirectory(prefix='shellquote-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); _, kernel_usb, uush, hi = sb.build(d, ir)
        iso = sb.package_iso(d, kernel_usb, uush, hi)
        chosen = PARTS[part] if part else ECHO_STEPS + FILE_STEPS
        steps = [(c, e) for c, e, _ in chosen] + [('exit', 'shell exit 0')]
        text = sd.boot(d, sb.USB_INPUT + ['-cdrom', str(iso), '-boot', 'd'], steps, 'quote')
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        wants = [x for _, _, x in chosen if x]
        for want in wants:
            assert want in lines, (want, text[-1500:])
        assert not any('"' in x for x in wants), 'expectations must not contain quotes'
        quoted = [l for l in lines if '"' in l]
        assert not quoted, ('quote byte leaked into output', quoted, text[-1500:])
        if not part or part == 'echo':
            assert text.count('hello world') == 1, text[-1500:]
        assert 'EXC ' not in text
        ev = os.environ.get('HS_SHELL_QUOTE_EVIDENCE')
        if ev:
            dest = Path(ev)/('ir' if ir else 'ast'); dest.mkdir(parents=True, exist_ok=True)
            for n in ('quote.ppm', 'serial', 'qemu.stderr'): shutil.copyfile(d/n, dest/n)
    print('ok shell quote', 'ir' if ir else 'ast', part or 'all')


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    part = None
    if '--steps' in sys.argv:
        part = sys.argv[sys.argv.index('--steps')+1]
        assert part in PARTS, part
    for ir in backends: run(ir, part)
    print(f'{len(backends)}/{len(backends)} shell quote gates')
