#!/usr/bin/env python3
"""Shell `echo TEXT > FILE` and `echo TEXT >> FILE` (B25 step 2), USB shell.

Typed over QEMU sendkeys on the USB-keyboard shell image (the default PS/2
image cannot type > or >>). Asserts create, truncate, append, the newline
inserted after an unterminated file, silent success, refusals (directory,
missing parent, missing target, extra words, a second redirect) that leave
files and directories untouched, that glued `a>b` stays literal text, and
that plain echo is unchanged. `>` stays an ordinary word elsewhere.
"""
import os, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd
import test_shell_shift  # noqa: F401  (extends the sendkey map with shifted keys)

SCRIPT = [
    ('echo hello > /r1', None),
    ('cat /r1', 'hello'),
    ('echo second line >> /r1', None),
    ('cat /r1', 'second line'),
    ('echo replaced > /r1', None),
    ('cat /r1', 'replaced'),
    ('sh /append.txt', None),
    ('cat /new1', 'made by append'),
    ('write /nn abc', None),
    ('echo def >> /nn', None),
    ('cat /nn', 'abc\ndef'),
    ('echo hi > /nodir/x', 'redirect: cannot write /nodir/x'),
    ('mkdir /d1', None),
    ('echo hi > /d1', 'redirect: cannot write /d1'),
    ('echo hi >> /d1', 'redirect: cannot write /d1'),
    ('echo hi >', 'redirect: missing redirect target'),
    ('echo hi > /a /b', 'redirect: one redirect target only'),
    ('echo hi > /c > /d', 'redirect: one redirect target only'),
    ('echo a>b|c<d', 'a>b|c<d'),
    ('cat /r1', 'replaced'),
    ('ls /d1', '(empty)'),
    ('echo plain words', 'plain words'),
    ('ls /', 'nn'),
    ('exit', 'shell exit 0'),
]


def run(ir):
    with tempfile.TemporaryDirectory(prefix='shellredir-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); _, kernel_usb, uush, hi = sb.build(d, ir)
        iso = sb.package_iso(d, kernel_usb, uush, hi,
                             extra={'append.txt': 'echo made by append >> /new1\n'})
        steps = [(c, e if e is not None else 'sh> ') for c, e in SCRIPT]
        text = sd.boot(d, sb.USB_INPUT + ['-cdrom', str(iso), '-boot', 'd'], steps, 'redirect')
        assert text.count('hello\n') == 2, text[-1500:]            # first cat, then cat after append
        assert text.count('replaced') == 2, text[-1500:]         # two cats, the refusals changed nothing
        assert text.count('redirect: cannot write') == 3, text[-1500:]
        assert text.count('redirect: one redirect target only') == 2, text[-1500:]
        assert text.count('redirect: missing redirect target') == 1, text[-1500:]
        ls = text[text.rindex('sh> \n', 0, text.index('plain words')):]
        for name in ('r1', 'new1', 'nn', 'd1'): assert name in ls.split('plain words', 1)[1], (name, text[-800:])
        for bad in ('\n/a\n', '\nb\n', '\nc\n', '\nd\n', 'a>b\n'):
            assert bad not in text.split('plain words', 1)[1].replace('a>b|c<d', ''), (bad, text[-800:])
        assert 'EXC ' not in text
        ev = os.environ.get('HS_SHELL_REDIRECT_EVIDENCE')
        if ev:
            dest = Path(ev)/('ir' if ir else 'ast'); dest.mkdir(parents=True, exist_ok=True)
            for n in ('redirect.ppm', 'serial', 'qemu.stderr'): shutil.copyfile(d/n, dest/n)
    print('ok shell redirect', 'ir' if ir else 'ast')


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    for ir in backends: run(ir)
    print(f'{len(backends)}/{len(backends)} shell redirect gates')
