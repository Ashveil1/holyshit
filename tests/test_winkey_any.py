#!/usr/bin/env python3
"""Any-window keyboard routing policy under both kernel backends."""
import contextlib, io, os, shutil, subprocess, sys, tempfile, time
import qemu_launch as ql
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from x64gen import build_xkernel
qemu = ql.binary()
if not qemu:
    ql.skip_or_fail('any-window key kernel pins')
for ir_backend in (True, False):
    with tempfile.TemporaryDirectory() as temp:
        d = Path(temp); image = d / 'kernel'; serial = d / 'serial'
        with contextlib.redirect_stdout(io.StringIO()):
            rc = build_xkernel(str(ROOT / 'kernel/kwanytest.holy'), str(image), ir_backend=ir_backend)
        assert not rc
        p = ql.launch(['-kernel', str(image), '-m', '256M', '-nic', 'none',
                       '-display', 'none', '-serial', 'file:' + str(serial)],
                      serial=serial, label=str(d / 'winkey_any'))
        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                out = serial.read_text(errors='replace') if serial.exists() else ''
                if 'wany-done\n' in out: break
                p.alive(out)
                time.sleep(.05)
            assert 'wany-done\n' in out and '\nfails 0\n' in out, out
            assert out.count('ok ') == 20, out
        finally:
            p.stop()
    print('ok any-window key recipient/FIFO/fairness/close pins', 'ir' if ir_backend else 'ast')
print('2/2 any-window key kernel gates')
