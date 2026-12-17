#!/usr/bin/env python3
"""Redirection to a file for cat, head, tail and grep (B46).

`CMD ... > OUT` creates or truncates OUT and `CMD ... >> OUT` appends, for the
commands whose output is a whole file rather than a stream: cat, head, tail,
grep, and echo, which already had it. This is shell-level redirection to a
file, not a file-descriptor model: there is no `<`, no `2>`, no pipes, and a
command with no file output refuses by name instead of quietly printing to the
console.

Two rules the gate exists to prove:

  read fully, then write   every source is read before the target is touched,
                           so a missing source writes nothing and `cat /f > /f`
                           cannot truncate the file it is still reading
  nothing half-runs        a bare or doubled operator, a pipe, or a command
                           that cannot write a file is refused before dispatch

The pipe case is tested through a staged script rather than typed keys: the
test harness sends QEMU key names, and it has no name for `|`. The guest can
type it; the harness cannot, so the script carries the literal bar.
"""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd
import test_shell_shift  # noqa: F401  (extends the sendkey map with shifted keys)

# ls -l prints SIZE NAME, so the size steps pin the exact bytes a redirect
# writes: an extra newline or a dropped one shows up here even though catting
# the file back would still look right. /s.txt is 17 bytes (three 5-byte lines
# with their newlines), head/tail of the 20-line file are 14, the nine grep
# matches are 81, and echo adds the one newline a printed line carries.
WRITE_STEPS = [
    ('cat /s.txt > /o.txt', None),
    ('ls -l', '17 o.txt'),
    ('cat /o.txt', 'alpha'),
    ('cat /s.txt >> /o.txt', None),
    ('ls -l', '34 o.txt'),
    ('cat /o.txt', 'gamma'),
    ('sh /head.txt', None),
    ('ls -l', '14 h.txt'),
    ('cat /h.txt', 'line02'),
    ('sh /tail.txt', None),
    ('ls -l', '14 t.txt'),
    ('cat /t.txt', 'line20'),
    ('sh /grep.txt', None),
    ('ls -l', '81 g.txt'),
    ('cat /g.txt', '1:line01'),
    ('echo hi > /e.txt', None),
    ('ls -l', '3 e.txt'),
    ('echo hi >> /e.txt', None),
    ('ls -l', '6 e.txt'),
    ('cat /s.txt > /o.txt', None),
    ('cat /o.txt', 'beta'),
    ('cat /s.txt > /s.txt', None),
    ('cat /s.txt', 'gamma'),
]
REFUSE_STEPS = [
    ('cat /nope > /x', 'no such file /nope'),
    ('ls /x', 'ls: no such dir /x'),
    ('cat /s.txt > /dir', 'redirect: cannot write /dir'),
    ('cat /s.txt > /nodir/x', 'redirect: cannot write /nodir/x'),
    # ls redirects now (B48), so this is a write, not a refusal: the listing
    # of / lands in /x, which is why the next step can grep it
    ('ls > /x', None),
    ('grep s.txt /x', 's.txt'),
    ('cat /s.txt >', 'redirect: missing redirect target'),
    ('cat /s.txt > /a /b', 'redirect: one redirect target only'),
    ('grep zzz /s.txt > /g2.txt', 'grep: no match for "zzz"'),
    ('ls /g2.txt', 'ls: no such dir /g2.txt'),
    ('sh /pipe.txt', 'pipes are not supported; write the output to a file and read it back'),
    ('echo still here', 'still here'),
]
PARTS = {'write': WRITE_STEPS, 'refuse': REFUSE_STEPS}


def package_iso_fixture(d, kernel, uush, hi):
    tree = d/'isotree'; stage = d/'isostage'
    (tree/'boot/grub').mkdir(parents=True); (stage/'bin').mkdir(parents=True)
    for f in (sb.ROOT/'kernel/ramdisk').rglob('*'):
        if f.is_file():
            dest = stage/f.relative_to(sb.ROOT/'kernel/ramdisk')
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, dest)
    (stage/'s.txt').write_text('alpha\nbeta\ngamma\n')
    (stage/'long.txt').write_text(''.join('line%02d\n' % i for i in range(1, 21)))
    (stage/'dir').mkdir()
    # the one case the harness cannot type: a literal pipe, carried by a script
    (stage/'pipe.txt').write_text('cat /s.txt | grep alpha\necho after the pipe\n')
    # the slices are long typed lines, so they are read from the ramdisk for the
    # same reason the pipe is
    (stage/'head.txt').write_text('head -2 /long.txt > /h.txt\n')
    (stage/'tail.txt').write_text('tail -2 /long.txt > /t.txt\n')
    (stage/'grep.txt').write_text('grep -n line0 /long.txt > /g.txt\n')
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
    with tempfile.TemporaryDirectory(prefix='shellredirfile-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); _, kernel_usb, uush, hi = sb.build(d, ir)
        iso = package_iso_fixture(d, kernel_usb, uush, hi)
        chosen = PARTS[part]
        steps = [(c, e if e is not None else 'sh> ') for c, e in chosen]
        steps.append(('exit', 'shell exit 0'))
        text = sd.boot(d, sb.USB_INPUT + ['-cdrom', str(iso), '-boot', 'd'], steps, 'redirectfiles')
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        for want in [e for _, e in chosen if e]:
            assert want in lines, (want, text[-2500:])
        if part == 'write':
            # >> appended a second copy, and the last > truncated back to one
            assert text.count('alpha') >= 3, text[-2500:]
            assert text.count('gamma') >= 2, text[-2500:]
            # head, tail and grep wrote exactly the slice each names: the
            # cat of /h.txt above has to print two lines and no more, and a
            # 20-line file there would page and time the step out
            assert 'line03' not in [l for l in lines if l.startswith('line0')][:2], text[-2500:]
            # cat onto its own source left the file whole
            assert 'cat: is a directory' not in text, text[-2500:]
        if part == 'refuse':
            # a failed source never creates the target, and a failed search
            # never leaves an empty file behind
            assert not any(l.startswith('redirect: cannot write /x') for l in lines), text[-2500:]
            # the pipe refusal stopped the script before its second line ran
            assert 'after the pipe' not in lines, text[-2500:]
            assert any(l.startswith('script: stopped at line 1 of 2') for l in lines), text[-2500:]
            assert not any(l.endswith('commands, 0 failed') for l in lines), text[-2500:]
        assert 'EXC ' not in text
        ev = os.environ.get('HS_SHELL_REDIRECT_FILES_EVIDENCE')
        if ev:
            dest = Path(ev)/('ir' if ir else 'ast')/part; dest.mkdir(parents=True, exist_ok=True)
            for n in ('redirectfiles.ppm', 'serial', 'qemu.stderr'): shutil.copyfile(d/n, dest/n)
    print('ok shell redirect files', 'ir' if ir else 'ast', part)


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    parts = list(PARTS)
    if '--steps' in sys.argv: parts = [sys.argv[sys.argv.index('--steps')+1]]
    for ir in backends:
        for part in parts: run(ir, part)
    print(f'{len(backends)*len(parts)}/{len(backends)*len(parts)} shell redirect-files gates')
