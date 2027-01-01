#!/usr/bin/env python3
"""Menu bar: the front app's name, and the clock it must not disturb.

Boots kernel/menubartest.holy on both backends and counts ink in the strip
where the name goes: none with no front app, glyphs with one, and the clock
pixels identical either way, because the bar is one row and everything in it
shares the space."""
from pathlib import Path
import qemu_launch as ql
import contextlib, io, os, sys, tempfile, time
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from x64gen import build_xkernel
qemu = ql.binary()
ql.skip_or_fail('menubar')
os.environ.setdefault('HSPATH', f'{ROOT}:{ROOT}/kernel')

ABORT_MARKERS = ('error: ', 'oom want ', 'panic: ', 'type error')
MIN_OK = 6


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
            rc = build_xkernel(str(ROOT / 'kernel/menubartest.holy'), str(image),
                               ir_backend=ir_backend)
        assert not rc, f'tick test kernel build failed ({backend})'
        serial = d / 'serial'
        p = ql.launch(['-kernel', str(image), '-serial', f'file:{serial}',
                       '-display', 'none', '-nic', 'none'],
                      serial=serial, label=str(d / 'menubar'))
        try:
            deadline = time.monotonic() + 60
            text = ''
            while time.monotonic() < deadline:
                text = serial.read_text(errors='replace') if serial.exists() else ''
                if 'MENUBAR TEST DONE' in text:
                    break
                why = aborted(text)
                if why:
                    raise AssertionError(
                        f'menubar aborted ({backend}) after '
                        f'{text.count(chr(10) + "ok ")} ok lines: {why}\n{text}')
                if p.poll() is not None:
                    raise AssertionError(
                        f'QEMU exited before MENUBAR TEST DONE ({backend})\n  %s' % p.why())
                time.sleep(0.1)
            else:
                raise AssertionError(f'timeout waiting for MENUBAR TEST DONE ({backend})')
            time.sleep(0.3)
            out = serial.read_text(errors='replace')
            why = aborted(out)
            assert not why, f'menubar aborted ({backend}): {why}\n{out}'
            assert 'MENUBAR TEST DONE 0' in out, f'menubar gate failures ({backend}):\n{out}'
            oks = out.count('\nok ') + (1 if out.startswith('ok ') else 0)
            assert oks >= MIN_OK, f'expected at least {MIN_OK} ok lines ({backend}), got {oks}:\n{out}'
            total += 1
            print(f'ok menubar {oks} ok lines: app name drawn, clock undisturbed ({backend})')
        finally:
            p.stop()
print(f'{total}/2 menubar gates (IR and AST)')
