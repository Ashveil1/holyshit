#!/usr/bin/env python3
"""Working directory in the shell (B32): cd, pwd and relative paths, over QEMU sendkeys.

Boots the USB-keyboard shell image (kshellusb) and types a session that
creates /d, enters it with `cd`, and then uses bare names: write/cat/append
/cp/mv/rm/ls with no argument all act on the working directory, `..` and `.`
resolve, an absolute path still means itself, and `cd` into a missing
directory is refused and leaves the directory unchanged. Typed keys are not
echoed to the serial log, so every expectation is an exact non-blank output
line. `run` and edit take the resolved path too; their argv is unchanged.
Before B32 the shell had no cd or pwd and treated every path as absolute,
so the first `cd /d` printed `unknown command: cd`.
"""
import os, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd

# (typed line, wait substring, exact output line)
FILES_STEPS = [
    ('mkdir /d', 'sh> ', None),
    ('cd /d', 'sh> ', None),
    ('pwd', '/d', '/d'),
    ('write f hey', 'sh> ', None),
    ('cat f', 'hey', 'hey'),
    ('cat /d/f', 'hey', 'hey'),
    ('ls', 'f', 'f'),
    ('cp f g', 'copied /d/f to /d/g', 'copied /d/f to /d/g'),
    ('mv g h', 'moved /d/g to /d/h', 'moved /d/g to /d/h'),
    ('rm h', 'sh> ', None),
    ('cat h', 'no such file /d/h', 'no such file /d/h'),
]
NAV_STEPS = [
    ('mkdir /d', 'sh> ', None),
    ('write /d/f hey', 'sh> ', None),
    ('cd /d', 'sh> ', None),
    ('cd /nope', 'cd: no such dir /nope', 'cd: no such dir /nope'),
    ('pwd', '/d', '/d'),
    ('mkdir sub', 'sh> ', None),
    ('cd sub', 'sh> ', None),
    ('pwd', '/d/sub', '/d/sub'),
    ('cat ../f', 'hey', 'hey'),
    ('cd ../..', 'sh> ', None),
    ('pwd', '/', '/'),
    ('cat d/f', 'hey', 'hey'),
    ('cd d', 'sh> ', None),
    ('cd', 'sh> ', None),
    ('pwd', '/', '/'),
]
# --steps files|nav runs one subset; each part is self-contained so one QEMU
# boot stays inside two minutes on pure TCG. CI runs the default (both).
PARTS = {'files': FILES_STEPS, 'nav': NAV_STEPS}


def run(ir, part):
    with tempfile.TemporaryDirectory(prefix='shellcd-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); _, kernel_usb, uush, hi = sb.build(d, ir)
        iso = sb.package_iso(d, kernel_usb, uush, hi)
        chosen = PARTS[part]
        steps = [(c, e) for c, e, _ in chosen] + [('exit', 'shell exit 0')]
        text = sd.boot(d, sb.USB_INPUT + ['-cdrom', str(iso), '-boot', 'd'], steps, 'cd')
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        wants = [x for _, _, x in chosen if x]
        # exact ordered subsequence of the non-blank output lines
        it = iter(lines)
        for want in wants:
            assert any(l == want for l in it), (want, text[-2000:])
        assert not any(l.startswith('unknown command') for l in lines), text[-2000:]
        assert 'EXC ' not in text
        ev = os.environ.get('HS_SHELL_CD_EVIDENCE')
        if ev:
            dest = Path(ev)/('ir' if ir else 'ast'); dest.mkdir(parents=True, exist_ok=True)
            for n in ('cd.ppm', 'serial', 'qemu.stderr'): shutil.copyfile(d/n, dest/n)
    print('ok shell cd', 'ir' if ir else 'ast', part)


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    parts = list(PARTS)
    if '--steps' in sys.argv: parts = [sys.argv[sys.argv.index('--steps')+1]]
    for ir in backends:
        for part in parts: run(ir, part)
    print(f'{len(backends)*len(parts)}/{len(backends)*len(parts)} shell cd gates')
