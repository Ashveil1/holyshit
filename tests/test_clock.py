#!/usr/bin/env python3
"""Menu-bar clock: the arithmetic and the source under it.

Boots kernel/clocktest.holy on both backends. The drawing is proved by the
captures, but the arithmetic is worth pinning: an off-by-one at the minute
rollover or a missing zero pad is a clock that lies once an hour. Also checks
the source is live and in range, and that the damaged region sits inside the
bar."""
from pathlib import Path
import qemu_launch as ql
import contextlib, io, os, sys, tempfile, time
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from x64gen import build_xkernel
qemu = ql.binary()
ql.skip_or_fail('clock')
os.environ.setdefault('HSPATH', f'{ROOT}:{ROOT}/kernel')

ABORT_MARKERS = ('error: ', 'oom want ', 'panic: ', 'type error')
MIN_OK = 11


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
            rc = build_xkernel(str(ROOT / 'kernel/clocktest.holy'), str(image),
                               ir_backend=ir_backend)
        assert not rc, f'tick test kernel build failed ({backend})'
        serial = d / 'serial'
        p = ql.launch(['-kernel', str(image), '-serial', f'file:{serial}',
                       '-display', 'none', '-nic', 'none'],
                      serial=serial, label=str(d / 'clock'))
        try:
            deadline = time.monotonic() + 60
            text = ''
            while time.monotonic() < deadline:
                text = serial.read_text(errors='replace') if serial.exists() else ''
                if 'CLOCK TEST DONE' in text:
                    break
                why = aborted(text)
                if why:
                    raise AssertionError(
                        f'clock aborted ({backend}) after '
                        f'{text.count(chr(10) + "ok ")} ok lines: {why}\n{text}')
                if p.poll() is not None:
                    raise AssertionError(
                        f'QEMU exited before CLOCK TEST DONE ({backend})\n  %s' % p.why())
                time.sleep(0.1)
            else:
                raise AssertionError(f'timeout waiting for CLOCK TEST DONE ({backend})')
            time.sleep(0.3)
            out = serial.read_text(errors='replace')
            why = aborted(out)
            assert not why, f'clock aborted ({backend}): {why}\n{out}'
            assert 'CLOCK TEST DONE 0' in out, f'clock gate failures ({backend}):\n{out}'
            oks = out.count('\nok ') + (1 if out.startswith('ok ') else 0)
            assert oks >= MIN_OK, f'expected at least {MIN_OK} ok lines ({backend}), got {oks}:\n{out}'
            total += 1
            print(f'ok clock {oks} ok lines: format, wrap, live source, region inside the bar ({backend})')
        finally:
            p.stop()
print(f'{total}/2 clock gates (IR and AST)')
