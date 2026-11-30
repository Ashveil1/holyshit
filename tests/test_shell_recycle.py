#!/usr/bin/env python3
"""User-session frame recycling (B23e): many program starts must not leak.

Before the teardown fix every shell/program start leaked ~4174 frames
(~16 MB, the hosted runtime arena), so a 256 MB guest ran dry after about
a dozen starts and kpmm's from-zero bitmap scan made each later start
slower than the last. Twenty `run /bin/hi` + `exit` cycles used to be
fatal; now they must all complete. Typed over QEMU sendkeys, default
shell image, IR and AST.
"""
import os, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd

CYCLES = 20


def run(ir):
    with tempfile.TemporaryDirectory(prefix='shellrecycle-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); kernel, _, uush, hi = sb.build(d, ir)
        iso = sb.package_iso(d, kernel, uush, hi)
        script = []
        for i in range(CYCLES):
            script.append(('run /bin/hi', 'program exit /bin/hi 0'))
            script.append(('exit', 'shell exit 0'))
        text = sd.boot(d, ['-cdrom', str(iso), '-boot', 'd'], script, 'recycle')
        assert text.count('program exit /bin/hi 0') == CYCLES, text[-800:]
        assert text.count('shell start') >= CYCLES + 1, text[-800:]
        ev = os.environ.get('HS_SHELL_RECYCLE_EVIDENCE')
        if ev:
            dest = Path(ev)/('ir' if ir else 'ast'); dest.mkdir(parents=True, exist_ok=True)
            for n in ('recycle.ppm', 'serial', 'qemu.stderr'): shutil.copyfile(d/n, dest/n)
    print('ok shell recycle x%d' % CYCLES, 'ir' if ir else 'ast')


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    for ir in backends: run(ir)
    print(f'{len(backends)}/{len(backends)} shell recycle gates')
