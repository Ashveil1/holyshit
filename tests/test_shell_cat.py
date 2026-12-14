#!/usr/bin/env python3
"""Shell `cat` with several files (B27).

Typed over QEMU sendkeys, default shell image, IR and AST. cat prints every
named file in argument order, each ending in a newline, reports a missing file
by name and still prints the files after it, and a lone missing file keeps the
old "no such file" text. A directory argument is named as a directory. The same file
twice prints twice. Only lowercase letters, digits, space, - . / are typed.
"""
import os, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd

SCRIPT = [
    ('write /ca alpha', None),
    ('write /cb bravo', None),
    ('write /cc charlie', None),
    ('cat /ca /cb /cc', 'charlie'),
    ('cat /cc /nope /ca', 'alpha'),
    ('cat /nope', 'no such file /nope'),
    ('mkdir /cd', None),
    ('cat /cd /cb', 'bravo'),
    ('cat /ca /ca', 'alpha'),
    ('cat', 'usage: cat <file>...'),
    ('exit', 'shell exit 0'),
]


def run(ir):
    with tempfile.TemporaryDirectory(prefix='shellcat-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); kernel, _, uush, hi = sb.build(d, ir)
        iso = sb.package_iso(d, kernel, uush, hi)
        steps = [(c, e if e is not None else 'sh> ') for c, e in SCRIPT]
        text = sd.boot(d, ['-cdrom', str(iso), '-boot', 'd'], steps, 'cat')
        # the serial log carries blank lines between outputs; compare the non-blank line sequence
        lines = [l.strip() for l in text.replace('sh> ', '').splitlines() if l.strip()]
        # write and mkdir report what they did (B43), so the sequence starts
        # with those lines and carries the `made /cd` before the cat of it
        want = ['wrote /ca', 'wrote /cb', 'wrote /cc',
                'alpha', 'bravo', 'charlie', 'charlie', 'no such file /nope', 'alpha',
                'no such file /nope', 'made /cd', 'cat: is a directory /cd',
                'bravo', 'alpha', 'alpha']
        i = lines.index('wrote /ca')
        assert lines[i:i+len(want)] == want, lines
        assert 'usage: cat <file>...' in text, text[-1500:]
        assert 'EXC ' not in text
        ev = os.environ.get('HS_SHELL_CAT_EVIDENCE')
        if ev:
            dest = Path(ev)/('ir' if ir else 'ast'); dest.mkdir(parents=True, exist_ok=True)
            for n in ('cat.ppm', 'serial', 'qemu.stderr'): shutil.copyfile(d/n, dest/n)
    print('ok shell cat', 'ir' if ir else 'ast')


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    for ir in backends: run(ir)
    print(f'{len(backends)}/{len(backends)} shell cat gates')
