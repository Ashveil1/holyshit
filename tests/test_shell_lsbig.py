#!/usr/bin/env python3
"""A directory bigger than one buffer lists in full (B36), over QEMU sendkeys.

Boots the USB-keyboard shell image (kshellusb) built from a staging tree that
carries 400 generated files in /big, so the directory's names need about
2000 bytes - well past the 1024-byte buffer the shell used to read a listing
through. `ls /big` must print every name, first to last, in creation order.

Before B36 the shell read a whole directory with one SYS_LS call into a
1024-byte buffer, so the kernel truncated the listing at whatever fit: about
200 names, with the rest silently missing, and `cp -r` / `rm -r` copied and
removed only that prefix. The kernel now returns one entry by position
(SYS_LSNAME) and the shell pages through it.

Typed keys are not echoed to the serial log, so the assertion counts exact
non-blank output lines of the shape fNNN.
"""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd

BIG = 400
NAME = 'f%03d'


def package_iso_big(d, kernel, uush, hi):
    # the shell_boot staging tree plus a generated /big directory; the image
    # is built here so the fixture never touches the shipped ramdisk
    tree = d/'isotree'; stage = d/'isostage'
    (tree/'boot/grub').mkdir(parents=True); (stage/'bin').mkdir(parents=True)
    for f in (sb.ROOT/'kernel/ramdisk').rglob('*'):
        if f.is_file():
            dest = stage/f.relative_to(sb.ROOT/'kernel/ramdisk')
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, dest)
    big = stage/'big'; big.mkdir()
    for i in range(BIG):
        (big/(NAME % i)).write_text('x\n')
    shutil.copyfile(uush, stage/'bin/uush'); shutil.copyfile(hi, stage/'bin/hi')
    subprocess.run([sys.executable, str(sb.ROOT/'scripts/mkramdisk.py'), str(stage),
                    str(tree/'boot/ramdisk.krfs')], check=True, capture_output=True)
    shutil.copyfile(kernel, tree/'boot/kernel.elf')
    (tree/'boot/grub/grub.cfg').write_text(sb.GRUB_CFG)
    cmd = ['grub-mkrescue', '-o', str(d/'shell.iso'), str(tree)]
    if os.environ.get('HS_TEST_GRUB_DIR'):
        cmd[1:1] = ['-d', os.environ['HS_TEST_GRUB_DIR']]
    subprocess.run(cmd, check=True, capture_output=True, timeout=120)
    return d/'shell.iso'


def run(ir):
    with tempfile.TemporaryDirectory(prefix='shellbig-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); _, kernel_usb, uush, hi = sb.build(d, ir)
        iso = package_iso_big(d, kernel_usb, uush, hi)
        steps = [('ls /big', 'f000'), ('exit', 'shell exit 0')]
        # 400 names at about 0.4s a line under TCG needs far more than the
        # default per-step waits; the gate is full-suite only, so it can take it
        text = sd.boot(d, sb.USB_INPUT + ['-cdrom', str(iso), '-boot', 'd'], steps, 'big',
                       expect_timeout=900, prompt_timeout=900)
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        names = [l for l in lines if len(l) == 4 and l[0] == 'f' and l[1:].isdigit()]
        assert len(names) == BIG, (len(names), names[:3], names[-3:], text[-2000:])
        assert names[0] == NAME % 0, names[:3]
        assert names[-1] == NAME % (BIG - 1), names[-3:]
        assert names == [NAME % i for i in range(BIG)], 'listing out of order'
        assert 'EXC ' not in text
        ev = os.environ.get('HS_SHELL_BIG_EVIDENCE')
        if ev:
            dest = Path(ev)/('ir' if ir else 'ast'); dest.mkdir(parents=True, exist_ok=True)
            for n in ('big.ppm', 'serial', 'qemu.stderr'): shutil.copyfile(d/n, dest/n)
    print('ok shell bigdir', 'ir' if ir else 'ast', BIG)


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    for ir in backends: run(ir)
    print(f'{len(backends)}/{len(backends)} shell bigdir gates')
