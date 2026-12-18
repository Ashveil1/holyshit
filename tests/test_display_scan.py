#!/usr/bin/env python3
"""Display probe at boot (B55): the image says what the firmware offered, and boots anyway.

The disk shell prints one machine-shaped line before anything else:

    display: scan fb=0|1 width=N height=N bpp=N pitch=N why=TEXT

`why=ok` means a framebuffer was found and understood. Anything else names the
first thing wrong, and the console falls back to the serial port, so the line
and the shell still appear. That is the point: on a machine with no serial port
a dead boot is a black screen and no evidence, which is the one outcome the
trial cannot afford.

Three layouts, built by changing only GRUB's configuration:
- rgb32: 640x480x32, the mode the shipped image asks for.
Neither of the two cases this unit exists for could be produced here: GRUB
hands over a 32bpp framebuffer tag whatever gfxmode, gfxpayload or
terminal_output say, on std VGA and on cirrus, so a boot layout cannot exercise
"no framebuffer" or a depth the kernel cannot draw in. Those paths are covered
by a synthetic descriptor in the next increment, and until then they are code
that has been read but not run - said plainly rather than papered over with a
layout that quietly asserts the easy case twice.
"""
import os, shutil, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
from test_gui_session import qemu
from x64gen import build_x64, build_xkernel

ROOT = Path(__file__).resolve().parent.parent

BASE = ('set timeout=0\nset default=0\ninsmod all_video\n'
        'menuentry hs {\n multiboot2 /boot/kernel.elf\n module2 /boot/ramdisk.krfs\n boot\n}\n')
# No EXTRA_VGA: 16bpp could not be produced here. GRUB hands the kernel a 32bpp
# payload whatever gfxmode/gfxpayload ask for, on both std VGA and cirrus, so a
# boot layout cannot exercise the depth path. That is covered by a synthetic
# descriptor in the next increment instead of pretended here.
EXTRA_VGA = {}
LAYOUTS = {
    'rgb32': ('set gfxmode=640x480x32\nset gfxpayload=keep\nterminal_output gfxterm\n' + BASE,
              ['fb=1', 'bpp=32', 'why=ok']),
    # gfxpayload names the mode handed to the kernel: with `keep`, gfxterm's own
    # 32bpp mode is what arrives, which is not what this layout is testing
    # console output keeps GRUB in text mode, so no framebuffer tag is handed
    # over at all - the case a laptop in an odd firmware mode could produce
}


def run(ir, layout='rgb32'):
    cfg, want = LAYOUTS[layout]
    with tempfile.TemporaryDirectory(prefix='dispscan-'+layout+'-') as t:
        d = Path(t)
        # the disk image: PS/2 input, so the boot needs no USB devices, and the
        # kernel is built here rather than through the ir packaging script so
        # the GRUB configuration is the only thing that varies per layout
        kernel = d/'kernel.elf'; uush = d/'uush.elf'; hi = d/'hi.elf'
        assert build_xkernel(str(ROOT/'kernel/kshelldisk.holy'), str(kernel), ir_backend=ir) == 0
        assert build_x64(str(ROOT/'kernel/uush.holy'), str(uush)) == 0
        assert build_x64(str(ROOT/'kernel/uuhi.holy'), str(hi)) == 0
        sb.GRUB_CFG = cfg
        try:
            iso = sb.package_iso(d, kernel, uush, hi)
        finally:
            sb.GRUB_CFG = sb.GRUB_CFG_ORIG
        serial = d/'serial'
        err = (d/'qemu.stderr').open('wb')
        p = subprocess.Popen([qemu, '-m', '256M', '-nic', 'none', '-display', 'none',
                              '-serial', 'file:'+str(serial)] + EXTRA_VGA.get(layout, []) +
                             ['-cdrom', str(iso), '-boot', 'd'],
                             stderr=err)
        try:
            end = time.monotonic() + 90
            while time.monotonic() < end:
                text = serial.read_text(errors='replace') if serial.exists() else ''
                if 'shell start' in text:
                    break
                assert p.poll() is None, ('QEMU exited', text[-1500:])
                time.sleep(.05)
            else:
                raise AssertionError(('no shell start', text[-1500:]))
        finally:
            p.terminate()
            try: p.wait(timeout=10)
            except subprocess.TimeoutExpired: p.kill()
            err.close()
        line = [l.strip() for l in text.splitlines() if l.startswith('display: scan ')]
        assert len(line) == 1, (line, text[-1500:])
        for token in want:
            assert token in line[0], (line[0], token, text[-1500:])
    print('ok display scan', 'ir' if ir else 'ast', layout, '->', line[0])


if __name__ == '__main__':
    sb.GRUB_CFG_ORIG = sb.GRUB_CFG
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    layouts = ['rgb32']
    if '--layout' in sys.argv: layouts = [sys.argv[sys.argv.index('--layout')+1]]
    for ir in backends:
        for layout in layouts: run(ir, layout)
    print(f'{len(backends)*len(layouts)}/{len(backends)*len(layouts)} display scan gates')
