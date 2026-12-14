#!/usr/bin/env python3
"""`sync` reports what it committed (B42), over QEMU sendkeys.

The shell used to answer `sync` with the single word `synced`, and a refusal
with `sync failed: no disk or volume refused`, which told the reader neither
how much was written nor whether a partial commit had landed.

Now one line either way:
  synced N bytes, generation G   the image that was committed, and the
                                 generation after the commit, which only moves
                                 on success
  sync failed: no disk; nothing written
  sync failed: image is N bytes, over the CAP cap; nothing written
  sync failed: volume is read-only (corrupt mount); nothing written

Parts:
  disk    a disposable volume: one sync reports generation 1, a second reports
          generation 2, which proves the counter is real and not a constant
  nodisk  the default image, which has no volume: the refusal names the missing
          disk and says nothing was written

Typed keys are not echoed to the serial log, so the lines are asserted exactly,
except the byte count on the disk part, which depends on the tree and is
matched with a regular expression and bounded instead.
"""
import os, re, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd

SYNCED = re.compile(r'^synced (\d+) bytes, generation (\d+)$')
NODISK = 'sync failed: no disk; nothing written'


def run(ir, part):
    with tempfile.TemporaryDirectory(prefix='shellsync-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); iso = sd.build(d, ir)
        if part == 'disk':
            disk = d/'disk.img'; disk.write_bytes(bytes(2*1024*1024))
            args = ['-cdrom', str(iso), '-boot', 'd',
                    '-drive', 'file='+str(disk)+',if=ide,format=raw']
            steps = [('write /n abc', 'sh> '), ('sync', 'synced', 'sh> '),
                     ('sync', 'synced', 'sh> '), ('exit', 'shell exit 0')]
        else:
            args = ['-cdrom', str(iso), '-boot', 'd']
            steps = [('sync', 'sync failed', 'sh> '), ('exit', 'shell exit 0')]
        text = sd.boot(d, args, steps, 'sync')
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        hits = [l for l in lines if l.startswith('synced ') or l.startswith('sync failed')]
        if part == 'disk':
            assert len(hits) == 2, (hits, text[-2000:])
            gens = []
            for i, hit in enumerate(hits):
                m = SYNCED.match(hit)
                assert m, (hit, text[-2000:])
                used, gen = int(m.group(1)), int(m.group(2))
                assert 0 < used < 4096, ('byte count must be the user image', used, hit)
                gens.append(gen)
            # the counter only moves on a successful commit, so two syncs in a
            # row must report 1 then 2
            assert gens == [1, 2], ('generation must move per commit', gens, hits)
            raw = disk.read_bytes()
            assert raw[:4] == b'KVOL', 'sync wrote no volume'
        else:
            assert hits == [NODISK], (hits, text[-2000:])
        assert 'EXC ' not in text
        ev = os.environ.get('HS_SHELL_SYNC_EVIDENCE')
        if ev:
            dest = Path(ev)/('ir' if ir else 'ast')/part; dest.mkdir(parents=True, exist_ok=True)
            for n in ('sync.ppm', 'serial', 'qemu.stderr'): shutil.copyfile(d/n, dest/n)
    print('ok shell sync', 'ir' if ir else 'ast', part)


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    parts = ('disk', 'nodisk')
    if '--steps' in sys.argv: parts = (sys.argv[sys.argv.index('--steps')+1],)
    for ir in backends:
        for part in parts: run(ir, part)
    print(f'{len(backends)*len(parts)}/{len(backends)*len(parts)} shell sync gates')
