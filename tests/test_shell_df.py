#!/usr/bin/env python3
"""`df` reports the volume (B39), over QEMU sendkeys.

Boots the USB-keyboard shell image (kshellusb) and asks the shell what the
persistent volume looks like:

  df   one line: `volume: used N B of 128 KiB, generation G`, where N is the
       KRFS image size the current tree would sync to, 128 KiB is the KVOL
       cap, and G is the volume generation counter. A volume latched read-only
       by a corrupt mount adds ` (read-only: corrupt volume)`.

B41: the packaged /bin is never serialized, in any mode, so N measures user
files only. A fresh default image therefore sits far under the cap instead of
365 KB over it, and this gate pins both halves of that: under the cap, and
small enough that /bin cannot be back in the image.

Parts:
  live   the shipped default image reports under the cap, small enough that
         /bin cannot be in it, and says nothing about refusing to sync
  over   the same image with a 130 KiB user file staged in reports over the
         cap and DOES say `(over cap: sync would refuse)`, so the warning
         cannot regress to silence without a red suite

The numbers are live, so this gate matches the line with a regular expression
instead of an exact string; everything else about the session is exact. Before
B39 the shell had no df and printed `unknown command: df`.
"""
import os, re, shutil, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd

LINE = re.compile(r'^volume: used (\d+) B of (\d+) KiB, generation (\d+)(.*)$')
STEPS = [('df', 'volume:', 'sh> ')]
BIG = 130 * 1024


def package_iso_extra(d, kernel, uush, hi, extra=None):
    # the shell_boot staging tree plus one generated user file when asked, so
    # the over-cap branch can be exercised without typing 130 KiB
    tree = d/'isotree'; stage = d/'isostage'
    (tree/'boot/grub').mkdir(parents=True); (stage/'bin').mkdir(parents=True)
    for f in (sb.ROOT/'kernel/ramdisk').rglob('*'):
        if f.is_file():
            dest = stage/f.relative_to(sb.ROOT/'kernel/ramdisk')
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, dest)
    if extra is not None:
        (stage/'big.dat').write_text('x' * extra)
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


PARTS = {'live': None, 'over': BIG}


def run(ir, part):
    with tempfile.TemporaryDirectory(prefix='shelldf-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); _, kernel_usb, uush, hi = sb.build(d, ir)
        iso = package_iso_extra(d, kernel_usb, uush, hi, PARTS[part])
        steps = list(STEPS) + [('exit', 'shell exit 0')]
        text = sd.boot(d, sb.USB_INPUT + ['-cdrom', str(iso), '-boot', 'd'], steps, 'df')
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        hits = [l for l in lines if l.startswith('volume:')]
        assert len(hits) == 1, (hits, text[-2000:])
        m = LINE.match(hits[0])
        assert m, (hits[0], text[-2000:])
        used, cap_kib, gen = int(m.group(1)), int(m.group(2)), int(m.group(3))
        cap = cap_kib * 1024
        assert cap == 131072, (cap, hits[0])
        assert used > 0, (used, text[-2000:])
        assert gen >= 0, (gen, text[-2000:])
        # the marker must agree with the number, whichever side of the cap the
        # image is on, and each part pins one side
        assert (used > cap) == ('over cap: sync would refuse' in hits[0]), (hits[0], text[-2000:])
        if part == 'live':
            # the cap is a user-file budget: a fresh default image holds no
            # user files and never carries /bin, so it sits under the cap and
            # df says nothing about refusing to sync
            assert used <= cap, (used, cap, hits[0])
            assert 'over cap' not in hits[0], hits[0]
            # /bin in the image would put this well past 300 KB (B39 measured
            # 365528 with it); a few dozen bytes of /motd and the root entry is
            # what a correct image looks like
            assert used < 4096, ('image looks like it carries /bin again', used, hits[0])
        else:
            # a 130 KiB user file really is over the cap, and the warning must
            # still fire: this is the branch that would otherwise regress to
            # silence with every suite green
            assert used > cap, ('a 130 KiB user file must push it over', used, cap, hits[0])
            assert 'over cap: sync would refuse' in hits[0], hits[0]
        assert 'read-only' not in hits[0], text[-2000:]
        assert not any(l.startswith('unknown command') for l in lines), text[-2000:]
        assert 'EXC ' not in text
        ev = os.environ.get('HS_SHELL_DF_EVIDENCE')
        if ev:
            dest = Path(ev)/('ir' if ir else 'ast')/part; dest.mkdir(parents=True, exist_ok=True)
            for n in ('df.ppm', 'serial', 'qemu.stderr'): shutil.copyfile(d/n, dest/n)
    print('ok shell df', 'ir' if ir else 'ast', part, used, gen)


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    parts = list(PARTS)
    if '--steps' in sys.argv: parts = [sys.argv[sys.argv.index('--steps')+1]]
    for ir in backends:
        for part in parts: run(ir, part)
    print(f'{len(backends)*len(parts)}/{len(backends)*len(parts)} shell df gates')
