#!/usr/bin/env python3
"""Serial wait helper (B29): wait for a complete serial line, not a prefix.

The guest prints "XHCI DONE ", then the number, then the newline as separate
serial writes. A host that stops at the bare prefix can read the file between
the writes and assert on a partial footer (seen in CI as "XHCI DONE " with no
number). serialwait.wait_serial waits for a full regex match. This test feeds a
fake serial file in pieces and checks the prefix is not enough, the full line
is, a dead process and a timeout both fail loudly with the text seen.
"""
import sys, threading, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import serialwait

with tempfile.TemporaryDirectory() as t:
    f = Path(t) / 'serial'
    f.write_text('XHCI START\nok init\nXHCI DONE ')
    read = lambda: f.read_text(errors='replace')

    def finish():
        time.sleep(0.4)
        with f.open('a') as h: h.write('0')
        time.sleep(0.4)
        with f.open('a') as h: h.write('\n')
    th = threading.Thread(target=finish); th.start()
    t0 = time.monotonic()
    out = serialwait.wait_serial(read, lambda: True, r'XHCI DONE [0-9]+\r?\n', time.monotonic() + 10, 'done')
    assert time.monotonic() - t0 >= 0.7, 'returned on a partial footer'
    assert out.endswith('XHCI DONE 0\n'), repr(out)
    th.join()
    # Already complete: returns at once.
    assert serialwait.wait_serial(read, lambda: True, r'XHCI DONE [0-9]+\r?\n', time.monotonic() + 5, 'done') == out
    # Timeout names what it was waiting for and shows the text.
    try:
        serialwait.wait_serial(read, lambda: True, r'NEVER [0-9]+\n', time.monotonic() + 0.3, 'never')
        raise SystemExit('FAIL timeout did not raise')
    except AssertionError as e:
        assert 'never' in str(e) and 'XHCI DONE 0' in str(e), str(e)
    # A dead process fails fast with the text.
    try:
        serialwait.wait_serial(read, lambda: False, r'NEVER [0-9]+\n', time.monotonic() + 30, 'dead')
        raise SystemExit('FAIL dead process did not raise')
    except AssertionError as e:
        assert 'exited' in str(e) and 'XHCI DONE 0' in str(e), str(e)
print('ok serialwait: full-line wait, partial footer rejected, timeout and exit loud')
