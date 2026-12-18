#!/usr/bin/env python3
"""Shell file commands `cp` and `append` (B24), boundaries and refusals.

Typed over QEMU sendkeys, default shell image, IR and AST. Asserts that
cp copies exactly (a copied ELF runs), never overwrites an existing file or
directory, refuses a missing or directory source and a missing destination
parent without leaving a partial file, and that append creates, appends,
inserts a newline after an unterminated file and refuses a directory or a
missing parent. Originals stay intact after every refusal. Only lowercase
letters, digits, space, - . / can be typed (the key table has no shift).
"""
import os, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd

SCRIPT = [
    ('cp /motd /copy1', 'copied /motd to /copy1'),
    ('cat /copy1', 'second line here'),
    ('cp /nope /x1', 'cp: cannot read /nope'),
    ('cp /motd /x1', 'copied /motd to /x1'),
    ('cp /hello.txt /keep', 'copied /hello.txt to /keep'),
    ('cp /motd /keep', 'cp: destination exists /keep'),
    ('cat /keep', 'hello from a ramdisk file'),
    ('mkdir /d1', None),
    ('cp /motd /d1', 'copied /motd to /d1/motd'),
    ('cp /d1 /e1', 'cp: is a directory /d1'),
    ('cp /motd /motd', 'cp: destination exists /motd'),
    ('cp /motd /nodir/x', 'cp: cannot write /nodir/x'),
    ('ls /nodir', 'no such dir'),
    ('cp /motd', 'usage: cp [-r] <src> <dst>'),
    ('append /log one', 'appended /log'),
    ('append /log two', 'appended /log'),
    ('cat /log', 'one\ntwo'),
    ('write /nn abc', None),
    ('append /nn def', 'appended /nn'),
    ('cat /nn', 'abc\ndef'),
    ('append /d1 x', 'append: cannot write /d1'),
    ('append /nodir/f x', 'append: cannot write /nodir/f'),
    ('append /log', 'usage: append <file> <text...>'),
    ('cp /bin/hi /hi2', 'copied /bin/hi to /hi2'),
    ('run /hi2', 'program exit /hi2 0'),
    ('cat /motd', 'holyshit test ramdisk'),
    ('ls /', 'etc'),
    ('exit', 'shell exit 0'),
]


def expected(script, needle):
    # How many times this message should appear: one per step that declares it
    # as its expectation. A hardcoded total turns a legitimate new case into a
    # red gate (test_ahci.py cost a three-hour run that way), while this still
    # catches a message that is printed twice or not at all.
    return sum(1 for _cmd, want in script if want and needle in want)

def run(ir):
    with tempfile.TemporaryDirectory(prefix='shellfiles-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); kernel, _, uush, hi = sb.build(d, ir)
        iso = sb.package_iso(d, kernel, uush, hi)
        steps = [(c, e if e is not None else 'sh> ') for c, e in SCRIPT]
        text = sd.boot(d, ['-cdrom', str(iso), '-boot', 'd'], steps, 'files')
        assert text.count('copied ') == expected(SCRIPT, 'copied '), text[-1500:]
        assert text.count('destination exists') == expected(SCRIPT, 'destination exists'), text[-1500:]
        assert text.count('cp: cannot read') == expected(SCRIPT, 'cp: cannot read'), text[-1500:]
        assert text.count('cp: is a directory') == expected(SCRIPT, 'cp: is a directory'), text[-1500:]
        assert text.count('cp: cannot write') == expected(SCRIPT, 'cp: cannot write'), text[-1500:]
        assert text.count('append: cannot write') == expected(SCRIPT, 'append: cannot write'), text[-1500:]
        assert text.count('program exit /hi2 0') == 1, text[-1500:]
        assert 'EXC ' not in text
        ev = os.environ.get('HS_SHELL_FILES_EVIDENCE')
        if ev:
            dest = Path(ev)/('ir' if ir else 'ast'); dest.mkdir(parents=True, exist_ok=True)
            for n in ('files.ppm', 'serial', 'qemu.stderr'): shutil.copyfile(d/n, dest/n)
    print('ok shell files', 'ir' if ir else 'ast')


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    for ir in backends: run(ir)
    print(f'{len(backends)}/{len(backends)} shell files gates')
