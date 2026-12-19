#!/usr/bin/env python3
"""`cat` pages a long file (B37), over QEMU sendkeys.

Boots the USB-keyboard shell image (kshellusb) built from a staging tree that
carries /long.txt with 40 numbered lines, so one `cat` is longer than the
console's 16 retained lines.

  cat FILE   prints 14 lines, then `--- more (Enter to continue, q to quit) ---`
             and reads one line from the keyboard: Enter prints the next page,
             a line starting with q stops with `cat: stopped`

A file of 14 lines or fewer prints exactly as before, with no marker and no
key read, so the existing cat gates are unaffected.

Typed keys are not echoed to the serial log, so every expectation is an exact
non-blank output line. Before B37 `cat` streamed the whole file with no bound
and the reader lost the start of it off the top of the screen.
"""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd

LINES = 40
MARK = '--- more (Enter to continue, q to quit) ---'


def package_iso_long(d, kernel, uush, hi):
    # the shell_boot staging tree plus a generated /long.txt; the image is
    # built here so the fixture never touches the shipped ramdisk
    tree = d/'isotree'; stage = d/'isostage'
    (tree/'boot/grub').mkdir(parents=True); (stage/'bin').mkdir(parents=True)
    for f in (sb.ROOT/'kernel/ramdisk').rglob('*'):
        if f.is_file():
            dest = stage/f.relative_to(sb.ROOT/'kernel/ramdisk')
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, dest)
    (stage/'long.txt').write_text(''.join('line%02d\n' % i for i in range(1, LINES+1)))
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


# (typed line, wait substring, prompt to wait for)
PAGER_STEPS = [
    ('cat /long.txt', MARK, MARK),
    ('', MARK, MARK),
    ('', 'line40', 'sh> '),
]
QUIT_STEPS = [
    ('cat /long.txt', MARK, MARK),
    ('q', 'cat: stopped', 'sh> '),
]
PARTS = {'pager': PAGER_STEPS, 'quit': QUIT_STEPS}


def run(ir, part):
    with tempfile.TemporaryDirectory(prefix='shellpage-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); _, kernel_usb, uush, hi = sb.build(d, ir)
        iso = package_iso_long(d, kernel_usb, uush, hi)
        steps = list(PARTS[part]) + [('exit', 'shell exit 0')]
        text = sd.boot(d, sb.USB_INPUT + ['-cdrom', str(iso), '-boot', 'd'], steps, 'pager')
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        body = [l for l in lines if l.startswith('line') and l[4:].isdigit()]
        if part == 'pager':
            # The mark is printed once per page and the page size is fixed by
            # the shell, so two pages is two marks. This number is tied to LINES
            # above: change the file length or the page size and it must change.
            assert text.count(MARK) == 2, (text.count(MARK), text[-2000:])
            assert 'cat: stopped' not in text, text[-2000:]
            assert body == ['line%02d' % i for i in range(1, LINES+1)], (body[:3], body[-3:], text[-2000:])
        else:
            # One page shown before the stop, so one mark - same tie to the
            # page size as above.
            assert text.count(MARK) == 1, (text.count(MARK), text[-2000:])
            assert 'cat: stopped' in text, text[-2000:]
            assert 'line14' in body and 'line15' not in body, (body[-3:], text[-2000:])
            assert 'line40' not in body, (body[-3:], text[-2000:])
        assert 'EXC ' not in text
        ev = os.environ.get('HS_SHELL_PAGER_EVIDENCE')
        if ev:
            dest = Path(ev)/('ir' if ir else 'ast')/part; dest.mkdir(parents=True, exist_ok=True)
            for n in ('pager.ppm', 'serial', 'qemu.stderr'): shutil.copyfile(d/n, dest/n)
    print('ok shell pager', 'ir' if ir else 'ast', part)


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    parts = list(PARTS)
    if '--steps' in sys.argv: parts = [sys.argv[sys.argv.index('--steps')+1]]
    for ir in backends:
        for part in parts: run(ir, part)
    print(f'{len(backends)*len(parts)}/{len(backends)*len(parts)} shell pager gates')
