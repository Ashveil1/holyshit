#!/usr/bin/env python3
"""`df` reports the volume (B39), over QEMU sendkeys.

Boots the USB-keyboard shell image (kshellusb) and asks the shell what the
persistent volume looks like:

  df   one line: `volume: USED of 131072 bytes, generation N`, where USED is
       the KRFS image size the current tree would sync to, 131072 is the KVOL
       cap, and N is the volume generation counter. A volume latched read-only
       by a corrupt mount adds ` (read-only: corrupt volume)`.

The numbers are live, so this gate matches the line with a regular expression
instead of an exact string; everything else about the session is exact. Before
B39 the shell had no df and printed `unknown command: df`.
"""
import os, re, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd

LINE = re.compile(r'^volume: (\d+) of 131072 bytes, generation (\d+)(.*)$')
STEPS = [('df', 'volume:', 'sh> ')]


def run(ir):
    with tempfile.TemporaryDirectory(prefix='shelldf-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); _, kernel_usb, uush, hi = sb.build(d, ir)
        iso = sb.package_iso(d, kernel_usb, uush, hi)
        steps = list(STEPS) + [('exit', 'shell exit 0')]
        text = sd.boot(d, sb.USB_INPUT + ['-cdrom', str(iso), '-boot', 'd'], steps, 'df')
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        hits = [l for l in lines if l.startswith('volume:')]
        assert len(hits) == 1, (hits, text[-2000:])
        m = LINE.match(hits[0])
        assert m, (hits[0], text[-2000:])
        used, gen = int(m.group(1)), int(m.group(2))
        assert used > 0, (used, text[-2000:])
        assert gen >= 0, (gen, text[-2000:])
        # the image the tree would sync to may be over the cap (the default
        # image carries /bin in the tree); when it is, df must say so
        assert (used > 131072) == ('over cap: sync would refuse' in hits[0]), (hits[0], text[-2000:])
        assert 'read-only' not in hits[0], text[-2000:]
        assert not any(l.startswith('unknown command') for l in lines), text[-2000:]
        assert 'EXC ' not in text
        ev = os.environ.get('HS_SHELL_DF_EVIDENCE')
        if ev:
            dest = Path(ev)/('ir' if ir else 'ast'); dest.mkdir(parents=True, exist_ok=True)
            for n in ('df.ppm', 'serial', 'qemu.stderr'): shutil.copyfile(d/n, dest/n)
    print('ok shell df', 'ir' if ir else 'ast', used, gen)


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    for ir in backends: run(ir)
    print(f'{len(backends)}/{len(backends)} shell df gates')
