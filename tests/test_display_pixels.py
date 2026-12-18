#!/usr/bin/env python3
"""The 16bpp screen word, drawn and read back (B57): truncation and field boundaries.

A laptop whose firmware offers only 16bpp is the machine this path exists for,
and wrong colours there look exactly like a broken display path - the one
outcome B55 exists to rule out. test_display_blocks proves the RGB565
descriptor is accepted; nothing proved the word it draws.

kernel/kdisp16test.holy draws each colour through kframebuffer.pixel() into a
buffer and prints the word that landed there, so this asserts the bytes the
screen would get. The cases are picked so that a packer which rounds rather
than truncates fails, and so does one that shifts a field to the wrong bit:
7/0/0 and 8/0/0 straddle the red field's first step, 0/3/0 and 0/4/0 the green
one, 0/0/7 and 0/0/8 the blue one, and 248/252/248 must collide with white.
"""
import os, shutil, subprocess, sys, tempfile, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from x64gen import build_xkernel

QEMU = os.environ.get('HS_TEST_QEMU') or shutil.which('qemu-system-x86_64')
# (colour as the kernel takes it, the RGB565 word it must store)
WANT = [
    (0, '0000'),          # black
    (16777215, 'ffff'),   # white: all three fields at full width
    (16744512, 'fc08'),   # 255/128/64: the mid value
    (16317688, 'ffff'),   # 248/252/248: same word as white, low bits dropped
    (458752, '0000'),     # 7/0/0: below the red field's first step
    (524288, '0800'),     # 8/0/0: exactly one step in red
    (768, '0000'),        # 0/3/0: below green's first step
    (1024, '0020'),       # 0/4/0: one step in green
    (7, '0000'),          # 0/0/7: below blue's first step
    (8, '0001'),          # 0/0/8: one step in blue
]


def run(ir):
    with tempfile.TemporaryDirectory(prefix='disp16-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); image = d/'kdisp16test.elf'
        assert build_xkernel(str(ROOT/'kernel/kdisp16test.holy'), str(image), ir_backend=ir) == 0
        serial = d/'serial'
        err = (d/'qemu.stderr').open('wb')
        p = subprocess.Popen([QEMU, '-m', '256M', '-nic', 'none', '-display', 'none',
                              '-serial', 'file:'+str(serial), '-kernel', str(image)], stderr=err)
        try:
            end = time.monotonic() + 60
            while time.monotonic() < end:
                text = serial.read_text(errors='replace') if serial.exists() else ''
                if 'disp16 done' in text:
                    break
                assert p.poll() is None, ('QEMU exited', text[-1500:])
                time.sleep(.05)
            else:
                raise AssertionError(('no disp16 lines', text[-1500:]))
        finally:
            p.terminate()
            try: p.wait(timeout=10)
            except subprocess.TimeoutExpired: p.kill()
            err.close()
        got = {}
        for line in text.splitlines():
            f = line.strip().split()
            if len(f) == 3 and f[0] == 'disp16' and f[1].isdigit():
                got[int(f[1])] = f[2]
        assert len(got) == len(WANT), (got, text[-1500:])
        for index, (color, word) in enumerate(WANT):
            assert got.get(index) == word, (index, color, word, got.get(index), text[-1500:])
        assert 'EXC ' not in text
    print('ok display pixels', 'ir' if ir else 'ast')


if __name__ == '__main__':
    if not QEMU:
        if os.environ.get('HS_REQUIRE_GUI') == '1':
            raise SystemExit('FAIL required display pixel gate: QEMU missing')
        print('skip display pixels: QEMU unavailable')
        sys.exit(0)
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    for ir in backends: run(ir)
    print(f'{len(backends)}/{len(backends)} display pixel gates')
