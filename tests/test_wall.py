#!/usr/bin/env python3
"""Wall clock: SYS_WALL is the CMOS RTC, read through the syscall layer.

This gate boots kernel/walltest.holy on both codegen backends and pins that the
time of day is real and that it moves at the tick counter's rate: readable, in
range for a day, advanced by about a second after a second of ticks, and free
of the jumps a read that straddles the chip's latch would produce. No literal
second is asserted, because the host clock is not the guest's business and a
test pinned to one would fail on the next machine.
"""
from pathlib import Path
import qemu_launch as ql
import contextlib, io, os, sys, tempfile, time
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from x64gen import build_xkernel
qemu = ql.binary()
ql.skip_or_fail('wall')
os.environ.setdefault('HSPATH', f'{ROOT}:{ROOT}/kernel')

ABORT_MARKERS = ('error: ', 'oom want ', 'panic: ', 'type error')
MIN_OK = 7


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
            rc = build_xkernel(str(ROOT / 'kernel/walltest.holy'), str(image),
                               ir_backend=ir_backend)
        assert not rc, f'tick test kernel build failed ({backend})'
        serial = d / 'serial'
        p = ql.launch(['-kernel', str(image), '-serial', f'file:{serial}',
                       '-display', 'none', '-nic', 'none'],
                      serial=serial, label=str(d / 'wall'))
        try:
            deadline = time.monotonic() + 60
            text = ''
            while time.monotonic() < deadline:
                text = serial.read_text(errors='replace') if serial.exists() else ''
                if 'WALL TEST DONE' in text:
                    break
                why = aborted(text)
                if why:
                    raise AssertionError(
                        f'wall aborted ({backend}) after '
                        f'{text.count(chr(10) + "ok ")} ok lines: {why}\n{text}')
                if p.poll() is not None:
                    raise AssertionError(
                        f'QEMU exited before WALL TEST DONE ({backend})\n  %s' % p.why())
                time.sleep(0.1)
            else:
                raise AssertionError(f'timeout waiting for WALL TEST DONE ({backend})')
            time.sleep(0.3)
            out = serial.read_text(errors='replace')
            why = aborted(out)
            assert not why, f'wall aborted ({backend}): {why}\n{out}'
            assert 'WALL TEST DONE 0' in out, f'wall gate failures ({backend}):\n{out}'
            oks = out.count('\nok ') + (1 if out.startswith('ok ') else 0)
            assert oks >= MIN_OK, f'expected at least {MIN_OK} ok lines ({backend}), got {oks}:\n{out}'
            total += 1
            print(f'ok wall {oks} ok lines: readable, in range, advancing, no jumps ({backend})')
        finally:
            p.stop()
print(f'{total}/2 wall gates (IR and AST)')
