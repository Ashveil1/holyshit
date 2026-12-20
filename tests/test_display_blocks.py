#!/usr/bin/env python3
"""Display probe against synthetic multiboot2 blocks (B55): the cases GRUB will not produce.

GRUB hands the kernel a 32bpp framebuffer tag whatever gfxmode, gfxpayload or
terminal_output say, on std VGA and on cirrus, so a boot layout cannot exercise
"no framebuffer" or a depth this kernel cannot draw in. kernel/kdisplaytest.holy
builds the blocks itself and calls probe_at(); three lines come out and all
three are asserted:

- notag: a multiboot2 block with only an end tag. The probe must say so and the
  boot must not die, because on a laptop with no serial port a dead boot is a
  black screen and no evidence.
- rgb565: a 16bpp tag in the one layout the kernel draws in, which must be
  accepted with the shifts the renderer needs.
- depth: an 8bpp palette tag. Nothing here can draw in it, so the line must
  name the depth and refuse it rather than draw in the wrong colours.
- masks: a 32bpp tag whose red and green claim the same position - a descriptor
  no renderer can honour, which must be refused with a reason rather than drawn
  wrong.
"""
import os, shutil, subprocess, sys, tempfile, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from x64gen import build_xkernel

QEMU = os.environ.get('HS_TEST_QEMU') or shutil.which('qemu-system-x86_64')
WANT = {
    'displaytest notag': ['fb=0', 'why=no framebuffer tag'],
    'displaytest rgb565': ['fb=1', 'bpp=16', 'why=ok'],
    'displaytest depth': ['fb=0', 'bpp=8', 'why=depth unsupported'],
    'displaytest masks': ['fb=0', 'bpp=32', 'why=RGB masks overlap'],
}


def run(ir):
    with tempfile.TemporaryDirectory(prefix='dispblocks-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); image = d/'kdisplaytest.elf'
        assert build_xkernel(str(ROOT/'kernel/kdisplaytest.holy'), str(image), ir_backend=ir) == 0
        serial = d/'serial'
        err = (d/'qemu.stderr').open('wb')
        p = subprocess.Popen([QEMU, '-m', '256M', '-nic', 'none', '-display', 'none',
                              '-serial', 'file:'+str(serial), '-kernel', str(image)], stderr=err)
        try:
            end = time.monotonic() + 60
            while time.monotonic() < end:
                text = serial.read_text(errors='replace') if serial.exists() else ''
                # Wait for four COMPLETE lines, not for the last line's prefix.
                # 'displaytest masks' appears as soon as the kernel has written
                # the first word of the fourth line, so a read that lands
                # between that word and the rest of it sees a truncated line
                # with none of the fields the assertions look for. That is a
                # race in this wait, not in the kernel: it failed a push run on
                # master as ('displaytest masks', 'fb=0') - a line that was
                # nothing but the prefix - while the identical tree passed the
                # same suite on the pull request. 'why=' is the last field of
                # every line, so a line carrying it is a line that finished.
                done = {p for p in WANT
                        if any(l.startswith(p) and 'why=' in l
                               for l in text.splitlines())}
                if len(done) == len(WANT):
                    break
                assert p.poll() is None, ('QEMU exited', text[-1500:])
                time.sleep(.05)
            else:
                raise AssertionError(('no displaytest lines', text[-1500:]))
        finally:
            p.terminate()
            try: p.wait(timeout=10)
            except subprocess.TimeoutExpired: p.kill()
            err.close()
        lines = [l.strip() for l in text.splitlines() if l.startswith('displaytest ')]
        assert len(lines) == 4, lines
        # The no-framebuffer branch of kdisplay.say(): one copy on the serial
        # port, not two. Every boot layout GRUB gives us has a framebuffer, so
        # this is the only place the branch runs - and it is the branch the
        # machine with no screen takes.
        assert text.count('sayfb0 one copy') == 1, text[-1200:]
        for prefix, tokens in WANT.items():
            line = [l for l in lines if l.startswith(prefix)]
            assert len(line) == 1, (prefix, lines)
            for token in tokens:
                assert token in line[0], (line[0], token)
        assert 'EXC ' not in text
    print('ok display blocks', 'ir' if ir else 'ast')


if __name__ == '__main__':
    if not QEMU:
        if os.environ.get('HS_REQUIRE_DISPLAY') == '1':
            raise SystemExit('FAIL required display block gate: QEMU missing')
        print('skip display blocks: QEMU unavailable')
        sys.exit(0)
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    for ir in backends: run(ir)
    print(f'{len(backends)}/{len(backends)} display block gates')
