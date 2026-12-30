#!/usr/bin/env python3
"""Compositor core: boot kcomptest under QEMU on both codegen backends and
require every window/z-order/hit-test/cursor/compose pixel assertion to
pass on a deterministic mock framebuffer."""
from pathlib import Path
import qemu_launch as ql
import contextlib, io, os, shutil, subprocess, sys, tempfile, time
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from x64gen import build_xkernel
qemu = ql.binary()
ql.skip_or_fail('kcomp')
os.environ.setdefault('HSPATH', f'{ROOT}:{ROOT}/kernel')
total = 0
for ir_backend in (True, False):
    backend = 'ir' if ir_backend else 'ast'
    with tempfile.TemporaryDirectory() as temp:
        d = Path(temp)
        image = d / 'kernel'
        with contextlib.redirect_stdout(io.StringIO()):
            rc = build_xkernel(str(ROOT / 'kernel/kcomptest.holy'), str(image), ir_backend=ir_backend)
        assert not rc, f'kcomp test kernel build failed ({backend})'
        serial = d / 'serial'
        p = ql.launch(['-kernel', str(image), '-serial', f'file:{serial}',
                       '-display', 'none', '-nic', 'none'],
                      serial=serial, label=str(d / 'kcomp'))
        try:
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                if serial.exists() and 'KCOMP TEST DONE' in serial.read_text(errors='replace'):
                    break
                if p.poll() is not None:
                    raise AssertionError(f'QEMU exited before KCOMP TEST DONE ({backend})\n  %s'
                                         % p.why())
                time.sleep(0.1)
            else:
                raise AssertionError(f'timeout waiting for KCOMP TEST DONE ({backend})')
            time.sleep(0.5)
            out = serial.read_text(errors='replace')
            assert 'KCOMP TEST DONE 0' in out, f'kcomp gate failures ({backend}):\n{out}'
            oks = out.count('\nok ') + (1 if out.startswith('ok ') else 0)
            # The kernel is the authority on how many assertions it makes: every
            # `expect(` in kcomptest.holy prints one ok line, and the definition
            # of expect itself is the one occurrence that prints nothing. A count
            # copied into this file goes stale the first time an assertion is
            # added, which is what a hardcoded 68 did.
            expected = (ROOT / 'kernel/kcomptest.holy').read_text(encoding='utf-8').count('expect(') - 1
            assert oks == expected, f'expected {expected} ok lines ({backend}), got {oks}:\n{out}'
            total += 1
            print(f'ok kcomp {oks}/{expected} registry, focus, drag and pixel assertions ({backend})')
        finally:
            p.stop()
print(f'{total}/2 kcomp gates (IR and AST)')
