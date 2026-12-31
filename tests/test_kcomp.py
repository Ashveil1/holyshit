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

# The guest reports its own failures on the serial line: a runtime abort
# ("error: unknown variable ...", the kernel's arena line, a type error) and
# a raised message both end the boot without reaching KCOMP TEST DONE. Those
# used to surface only as "timeout waiting for KCOMP TEST DONE" after the
# full 60 s, which is indistinguishable from a slow guest and says nothing
# about what broke: #672 landed with a kernel that aborted on an unbound
# global, and the gate could only call it slow. Fail on the guest's own line
# instead, at the moment it appears.
ABORT_MARKERS = ('error: ', 'oom want ', 'panic: ', 'type error')

def aborted(text):
    for line in text.splitlines():
        if line.startswith(ABORT_MARKERS) or ' oom want ' in line:
            return line.strip()
    return None

# Floor, not an exact count: an exact number turns every added assertion into
# a red gate, and a permanently red gate is how an abort rode in behind it.
# The floor itself is derived from the kernel, because a copied number goes
# stale the first time an assertion is added: that is what a hardcoded 68 did,
# and a hardcoded 87 would do it again. Every `expect(` in kcomptest.holy
# prints one ok line, and the definition of expect is the one occurrence that
# prints nothing.
MIN_OK = ((ROOT / 'kernel/kcomptest.holy').read_text(encoding='utf-8')
          .count('expect(') - 1)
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
            text = ''
            while time.monotonic() < deadline:
                text = serial.read_text(errors='replace') if serial.exists() else ''
                if 'KCOMP TEST DONE' in text:
                    break
                why = aborted(text)
                if why:
                    raise AssertionError(
                        f'kcomp aborted ({backend}) after {text.count(chr(10) + "ok ")} ok lines: {why}\n{text}')
                if p.poll() is not None:
                    raise AssertionError(f'QEMU exited before KCOMP TEST DONE ({backend})\n  %s'
                                         % p.why())
                time.sleep(0.1)
            else:
                raise AssertionError(f'timeout waiting for KCOMP TEST DONE ({backend})')
            time.sleep(0.5)
            out = serial.read_text(errors='replace')
            why = aborted(out)
            assert not why, f'kcomp aborted ({backend}) after {out.count(chr(10) + "ok ")} ok lines: {why}\n{out}'
            assert 'KCOMP TEST DONE 0' in out, f'kcomp gate failures ({backend}):\n{out}'
            oks = out.count('\nok ') + (1 if out.startswith('ok ') else 0)
            assert oks >= MIN_OK, f'expected at least {MIN_OK} ok lines ({backend}), got {oks}:\n{out}'
            total += 1
            print(f'ok kcomp {oks} ok lines, floor {MIN_OK}, registry, focus, drag and pixel assertions ({backend})')
        finally:
            p.stop()
print(f'{total}/2 kcomp gates (IR and AST)')
