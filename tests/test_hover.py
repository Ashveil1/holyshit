#!/usr/bin/env python3
"""Dock hover: the tile under the pointer lifts and brightens.

Boots kernel/hovertest.holy on both backends and checks the two things a still
frame can show - the row above an unhovered tile is background and becomes
tile when hovered, and the hovered tile is brighter - plus the repaint rule:
the state changes when the tile under the pointer changes and not otherwise."""
from pathlib import Path
import qemu_launch as ql
import contextlib, io, os, sys, tempfile, time
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from x64gen import build_xkernel
qemu = ql.binary()
ql.skip_or_fail('hover')
os.environ.setdefault('HSPATH', f'{ROOT}:{ROOT}/kernel')

ABORT_MARKERS = ('error: ', 'oom want ', 'panic: ', 'type error')
MIN_OK = 8


def aborted(text):
    for line in text.splitlines():
        if line.startswith(ABORT_MARKERS) or ' oom want ' in line:
            return line.strip()
    return None


total = 0
for ir_backend in (True, False):
    backend = 'ir' if ir_backend else 'ast'
    with tempfile.TemporaryDirectory() as temp:
        d = Path(temp)
        image = d / 'kernel'
        with contextlib.redirect_stdout(io.StringIO()):
            rc = build_xkernel(str(ROOT / 'kernel/hovertest.holy'), str(image),
                               ir_backend=ir_backend)
        assert not rc, f'tick test kernel build failed ({backend})'
        serial = d / 'serial'
        p = ql.launch(['-kernel', str(image), '-serial', f'file:{serial}',
                       '-display', 'none', '-nic', 'none'],
                      serial=serial, label=str(d / 'hover'))
        try:
            deadline = time.monotonic() + 60
            text = ''
            while time.monotonic() < deadline:
                text = serial.read_text(errors='replace') if serial.exists() else ''
                if 'HOVER TEST DONE' in text:
                    break
                why = aborted(text)
                if why:
                    raise AssertionError(
                        f'hover aborted ({backend}) after '
                        f'{text.count(chr(10) + "ok ")} ok lines: {why}\n{text}')
                if p.poll() is not None:
                    raise AssertionError(
                        f'QEMU exited before HOVER TEST DONE ({backend})\n  %s' % p.why())
                time.sleep(0.1)
            else:
                raise AssertionError(f'timeout waiting for HOVER TEST DONE ({backend})')
            time.sleep(0.3)
            out = serial.read_text(errors='replace')
            why = aborted(out)
            assert not why, f'hover aborted ({backend}): {why}\n{out}'
            assert 'HOVER TEST DONE 0' in out, f'hover gate failures ({backend}):\n{out}'
            oks = out.count('\nok ') + (1 if out.startswith('ok ') else 0)
            assert oks >= MIN_OK, f'expected at least {MIN_OK} ok lines ({backend}), got {oks}:\n{out}'
            total += 1
            print(f'ok hover {oks} ok lines: lift, brighten, and repaint only on change ({backend})')
        finally:
            p.stop()
print(f'{total}/2 hover gates (IR and AST)')
