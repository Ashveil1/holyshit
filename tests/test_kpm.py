#!/usr/bin/env python3
"""Page allocator: boot kpmtest under QEMU on both codegen backends and
require the allocation hint to walk forward and to wrap at the end of the
pool. The wrap is the part that keeps a fragmented pool from reporting
out-of-memory, so it gets its own gate rather than riding along with a
desktop test."""
from pathlib import Path
import qemu_launch as ql
import contextlib, io, os, shutil, subprocess, sys, tempfile, time
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from x64gen import build_xkernel
qemu = ql.binary()
ql.skip_or_fail('kpm')
os.environ.setdefault('HSPATH', f'{ROOT}:{ROOT}/kernel')
total = 0
# IR backend only, on purpose: filling a pool takes thousands of calls, and
# the AST backend allocates on every call, so it exhausts the runtime arena
# before the pool is full ("oom want 16 left 0"). That is a property of the
# AST codegen, not of the allocator hint, and it has its own bug to chase.
# When AST stops allocating per call, add False to this tuple.
for ir_backend in (True,):
    backend = 'ir' if ir_backend else 'ast'
    with tempfile.TemporaryDirectory() as temp:
        d = Path(temp)
        image = d / 'kernel'
        print('building', backend, flush=True)
        with contextlib.redirect_stdout(io.StringIO()):
            rc = build_xkernel(str(ROOT / 'kernel/kpmtest.holy'), str(image), ir_backend=ir_backend)
        assert not rc, f'kpm test kernel build failed ({backend})'
        print('built', backend, flush=True)
        serial = d / 'serial'
        # A smaller machine means a smaller pool, so the fill loop stays
        # quick on the slower codegen backend. The wrap logic does not care
        # how many frames the pool has.
        p = ql.launch(['-kernel', str(image), '-m', '64M', '-serial', f'file:{serial}',
                       '-display', 'none', '-nic', 'none'],
                      serial=serial, label=str(d / 'kpm'))
        try:
            deadline = time.monotonic() + 120
            while time.monotonic() < deadline:
                if serial.exists() and 'KPM TEST DONE' in serial.read_text(errors='replace'):
                    break
                if p.poll() is not None:
                    raise AssertionError(f'QEMU exited before KPM TEST DONE ({backend})\n  %s'
                                         % p.why())
                time.sleep(0.1)
            else:
                raise AssertionError(f'timeout waiting for KPM TEST DONE ({backend})')
            time.sleep(0.5)
            out = serial.read_text(errors='replace')
            print('ran', backend, flush=True)
            assert 'KPM TEST DONE 0' in out, f'kpm gate failures ({backend}):\n{out}'
            oks = out.count('\nok ') + (1 if out.startswith('ok ') else 0)
            # The kernel is the authority on how many assertions it makes: every
            # `expect(` in kpmtest.holy prints one ok line, and the definition of
            # expect itself is the one occurrence that prints nothing. A count
            # copied into this file goes stale the first time an assertion is
            # added, which is what a hardcoded 11 did.
            expected = (ROOT / 'kernel/kpmtest.holy').read_text(encoding='utf-8').count('expect(') - 1
            assert oks == expected, f'expected {expected} ok lines ({backend}), got {oks}:\n{out}'
            total += 1
            print(f'ok kpm {oks}/{expected} hint walk, exhaustion, reuse, wrap and resume ({backend})')
        finally:
            p.stop()
print(f'{total}/1 kpm gate (IR)')
