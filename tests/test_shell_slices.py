#!/usr/bin/env python3
"""head, tail and grep over QEMU sendkeys (B44).

The shell could show a whole file and page it, but not a slice of it, and not
find a line in it. Three shell-side commands, all built on one readlines
helper so they agree on what a line is:

  head [-N] FILE   the first N lines, default 10; a shorter file prints whole
  tail [-N] FILE   the last N lines, default 10; same
  grep [-n] PAT   lines containing PAT, a literal substring, not a regular
                   expression; -n adds the 1-based line number, and with more
                   than one FILE each line is prefixed with its path

Distinguishable outcomes in one line each: matches, `grep: no match for "PAT"`
when nothing matched, `grep: no such file PATH` for a missing file while the
remaining files are still searched, and `head: bad line count -x` for a count
that is not a positive integer.

The fixture is staged into the ramdisk, not typed: /long.txt with 20 numbered
lines and /pat.txt with four lines, two of which contain the word needle.
"""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd

HEAD_STEPS = [
    ('head /long.txt', 'line10', None),
    ('head -3 /long.txt', 'line03', 'line03'),
    ('tail /long.txt', 'line20', None),
    ('tail -2 /long.txt', 'line19', 'line19'),
]
GREP_STEPS = [
    ('grep needle /pat.txt', 'needle one', 'needle one'),
    ('grep -n needle /pat.txt', '2:needle one', '2:needle one'),
    ('grep zzz /pat.txt', 'no match', 'grep: no match for "zzz"'),
    ('sh /gg.txt', 'no such file', 'grep: no such file /nope'),
    ('head -x /long.txt', 'bad line count', 'head: bad line count -x'),
]
PARTS = {'head': HEAD_STEPS, 'grep': GREP_STEPS}


def package_iso_fixture(d, kernel, uush, hi):
    tree = d/'isotree'; stage = d/'isostage'
    (tree/'boot/grub').mkdir(parents=True); (stage/'bin').mkdir(parents=True)
    for f in (sb.ROOT/'kernel/ramdisk').rglob('*'):
        if f.is_file():
            dest = stage/f.relative_to(sb.ROOT/'kernel/ramdisk')
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, dest)
    (stage/'long.txt').write_text(''.join('line%02d\n' % i for i in range(1, 21)))
    (stage/'pat.txt').write_text('alpha\nneedle one\nbeta\nneedle two\n')
    # 26 characters typed as single key events, so it is read from the ramdisk
    (stage/'gg.txt').write_text('grep needle /nope /pat.txt\n')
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


def run(ir, part):
    with tempfile.TemporaryDirectory(prefix='shellslice-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); _, kernel_usb, uush, hi = sb.build(d, ir)
        iso = package_iso_fixture(d, kernel_usb, uush, hi)
        chosen = PARTS[part]
        steps = [(c, e if e else 'sh> ') for c, e, _ in chosen] + [('exit', 'shell exit 0')]
        text = sd.boot(d, sb.USB_INPUT + ['-cdrom', str(iso), '-boot', 'd'], steps, 'slices')
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        it = iter(lines)
        for want in [x for _, _, x in chosen if x]:
            assert any(l == want for l in it), (want, text[-2000:])
        if part == 'head':
            # head's default is exactly the first ten lines, in order
            i = lines.index('line01')
            assert lines[i:i + 10] == ['line%02d' % n for n in range(1, 11)], (lines[i:i + 12], text[-2000:])
            # tail's default is exactly the last ten
            j = lines.index('line11', i + 10)
            assert lines[j:j + 10] == ['line%02d' % n for n in range(11, 21)], (lines[j:j + 12], text[-2000:])
        assert not any(l.startswith('unknown command') for l in lines), text[-2000:]
        assert 'EXC ' not in text
        ev = os.environ.get('HS_SHELL_SLICES_EVIDENCE')
        if ev:
            dest = Path(ev)/('ir' if ir else 'ast')/part; dest.mkdir(parents=True, exist_ok=True)
            for n in ('slices.ppm', 'serial', 'qemu.stderr'): shutil.copyfile(d/n, dest/n)
    print('ok shell slices', 'ir' if ir else 'ast', part)


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    parts = list(PARTS)
    if '--steps' in sys.argv: parts = [sys.argv[sys.argv.index('--steps')+1]]
    for ir in backends:
        for part in parts: run(ir, part)
    print(f'{len(backends)*len(parts)}/{len(backends)*len(parts)} shell slices gates')
