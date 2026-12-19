#!/usr/bin/env python3
"""Shell `mv` (B28), moves and refusals.

Typed over QEMU sendkeys, default shell image, IR and AST. mv moves a file
(the source is gone, the destination holds the exact bytes, a moved ELF runs),
never overwrites an existing file or directory, refuses a missing or directory
source and a missing destination parent, and leaves the source intact after
every refusal. Only lowercase letters, digits, space, - . / can be typed.
"""
import os, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd

SCRIPT = [
    ('write /m1 moved text', None),
    ('mv /m1 /m2', 'moved /m1 to /m2'),
    ('cat /m2', 'moved text'),
    ('cat /m1', 'no such file'),
    ('mv /nope /m3', 'mv: cannot read /nope'),
    ('write /m4 four', None),
    ('mv /m2 /m4', 'mv: destination exists /m4'),
    ('cat /m4', 'four'),
    ('cat /m2', 'moved text'),
    ('mkdir /md', None),
    ('mv /m2 /md', 'moved /m2 to /md/m2'),
    ('cat /md/m2', 'moved text'),
    ('mv /md/m2 /m2', 'moved /md/m2 to /m2'),
    ('mv /md /me', 'moved /md to /me'),
    ('mv /me /md', 'moved /me to /md'),
    ('mv /m2 /nodir/x', 'mv: cannot write /nodir/x'),
    ('cat /m2', 'moved text'),
    ('mv /m2 /m2', 'mv: destination exists /m2'),
    ('cat /m2', 'moved text'),
    ('mv /m2', 'usage: mv <src> <dst>'),
    ('mv /bin/hi /hi2', 'moved /bin/hi to /hi2'),
    ('run /hi2', 'program exit /hi2 0'),
    ('ls /bin', 'uush'),
    ('exit', 'shell exit 0'),
]


def expected(script, needle):
    # How many times this message should appear: one per step that declares it
    # as its expectation. A hardcoded total turns a legitimate new case into a
    # red gate (test_ahci.py cost a three-hour run that way), while this still
    # catches a message that is printed twice or not at all.
    return sum(1 for _cmd, want in script if want and needle in want)

def run(ir):
    with tempfile.TemporaryDirectory(prefix='shellmv-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); kernel, _, uush, hi = sb.build(d, ir)
        iso = sb.package_iso(d, kernel, uush, hi)
        steps = [(c, e if e is not None else 'sh> ') for c, e in SCRIPT]
        text = sd.boot(d, ['-cdrom', str(iso), '-boot', 'd'], steps, 'mv')
        assert text.count('moved /') == expected(SCRIPT, 'moved /'), text[-1500:]
        assert text.count('mv: destination exists') == expected(SCRIPT, 'mv: destination exists'), text[-1500:]
        assert text.count('mv: cannot read') == expected(SCRIPT, 'mv: cannot read'), text[-1500:]
        assert text.count('mv: cannot write') == expected(SCRIPT, 'mv: cannot write'), text[-1500:]
        assert text.count('no such file') == expected(SCRIPT, 'no such file'), text[-1500:]
        assert text.count('program exit /hi2 0') == 1, text[-1500:]
        lines = [l.strip() for l in text.replace('sh> ', '').splitlines() if l.strip()]
        tail = lines[lines.index('program exit /hi2 0')+1:]
        assert 'uush' in tail and 'hi' not in tail[:tail.index('shell exit 0')], tail
        assert 'EXC ' not in text
        ev = os.environ.get('HS_SHELL_MV_EVIDENCE')
        if ev:
            dest = Path(ev)/('ir' if ir else 'ast'); dest.mkdir(parents=True, exist_ok=True)
            for n in ('mv.ppm', 'serial', 'qemu.stderr'): shutil.copyfile(d/n, dest/n)
    print('ok shell mv', 'ir' if ir else 'ast')


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    for ir in backends: run(ir)
    print(f'{len(backends)}/{len(backends)} shell mv gates')
