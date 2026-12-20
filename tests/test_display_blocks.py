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


def complete_lines(text):
    """The expected lines that are fully written, i.e. carry their last field."""
    return {p for p in WANT
            if any(l.startswith(p) and 'why=' in l for l in text.splitlines())}


def wait_for_lines(read, alive, limit=60.0, clock=time.monotonic,
                   sleep=time.sleep):
    """Read until all four lines are complete, then return the text.

    The first version of this broke as soon as the substring 'displaytest
    masks' appeared, which is the first word of the fourth line - so a read
    that landed inside that line's write window saw a line with no fields in
    it and the token assertions failed on it. It cost a red push run on master
    as ('displaytest masks', 'fb=0'). Waiting for the last field of every line
    means there is no state in which a partial line satisfies the wait.
    """
    end = clock() + limit
    text = ''
    while clock() < end:
        text = read()
        if len(complete_lines(text)) == len(WANT):
            return text
        assert alive(), ('QEMU exited', text[-1500:])
        sleep(.05)
    raise AssertionError(('no displaytest lines', text[-1500:]))


def self_check():
    """Reproduce the truncation window without QEMU, in milliseconds."""
    partial = ('displaytest notag fb=0 why=no framebuffer tag\n'
               'displaytest rgb565 fb=1 bpp=16 why=ok\n'
               'displaytest depth fb=0 bpp=8 why=depth unsupported\n'
               'displaytest masks')
    full = partial + ' fb=0 bpp=32 why=RGB masks overlap\n'
    # the fixture has to keep exercising the window: the old condition, which
    # was `if 'displaytest masks' in text: break`, stops on this partial text
    assert 'displaytest masks' in partial
    reads = []

    def read():
        reads.append(len(reads))
        return partial if len(reads) == 1 else full

    class Clock:
        def __init__(self): self.t = 0.0
        def __call__(self): self.t += 1.0; return self.t

    got = wait_for_lines(read, lambda: True, clock=Clock(), sleep=lambda s: None)
    assert got == full, 'the wait stopped before the last line was complete'
    assert len(reads) == 2, reads
    print('ok display wait self-check')


def run(ir):
    with tempfile.TemporaryDirectory(prefix='dispblocks-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); image = d/'kdisplaytest.elf'
        assert build_xkernel(str(ROOT/'kernel/kdisplaytest.holy'), str(image), ir_backend=ir) == 0
        serial = d/'serial'
        err = (d/'qemu.stderr').open('wb')
        p = subprocess.Popen([QEMU, '-m', '256M', '-nic', 'none', '-display', 'none',
                              '-serial', 'file:'+str(serial), '-kernel', str(image)], stderr=err)
        try:
            text = wait_for_lines(
                lambda: serial.read_text(errors='replace') if serial.exists() else '',
                lambda: p.poll() is None)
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
    self_check()
    if not QEMU:
        if os.environ.get('HS_REQUIRE_DISPLAY') == '1':
            raise SystemExit('FAIL required display block gate: QEMU missing')
        print('skip display blocks: QEMU unavailable')
        sys.exit(0)
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    for ir in backends: run(ir)
    print(f'{len(backends)}/{len(backends)} display block gates')
