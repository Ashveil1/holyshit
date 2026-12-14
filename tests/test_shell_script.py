#!/usr/bin/env python3
"""sh FILE: a file of plain command lines, run through the same dispatch (B45).

A script is not a language. Every line is a command that could have been typed,
handled by the same runline() the prompt uses, so nothing about a script can
drift away from the interactive shell. Blank lines and lines whose first
non-space character is `#` are skipped.

What the reader is told:
  script /s.txt: 4 commands, 0 failed      a full run, and only a full run
  script: stopped at line 2 of 4; 1 command ran   a line refused, so the rest
                                                  did not run and the success
                                                  sentence is never printed

Interactive commands are refused inside a script, because a script has nobody
to type: `sh` (no nesting), `run` (it replaces the shell and would kill the
script), and `edit` (it reads the keyboard). `exit` stops the script and says
so, leaving the shell alive. The pager is bypassed, so `cat` of a long file
inside a script prints the whole file instead of waiting for Enter.

The scripts are staged into the ramdisk, not typed: the typed input is only
`sh /name`, which is what keeps this gate to a handful of keystrokes per boot.
"""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd

# every command that can run in a script, once, in one file: the check that
# catches a branch of the dispatch that fell through into the next one
ALL_LINES = [
    'echo alpha',
    'write /o.txt beta',
    'append /o.txt gamma',
    'cat /o.txt',
    'ls /',
    'pwd',
    'mkdir /d1',
    'cp /o.txt /o2.txt',
    'mv /o2.txt /o3.txt',
    'head -2 /long.txt',
    'tail -2 /long.txt',
    'grep line01 /long.txt',
    'cat /long.txt',
    'rm /o3.txt',
    'rm -r /d1',
    'df',
    'help sh',
    'echo done',
]

RUN_STEPS = [
    ('sh /s.txt', 'script /s.txt: 4 commands, 0 failed', None),
    ('sh /bad.txt', 'script: stopped at line 2 of 4; 1 command ran', None),
    ('sh /fail.txt', 'script: stopped at line 2 of 3; 1 command ran', None),
    ('sh /ex.txt', 'script: line 2: exit', None),
    ('sh /all.txt', 'script /all.txt: %d commands, 0 failed' % len(ALL_LINES), None),
]
REFUSE_STEPS = [
    ('sh /nest.txt', 'script: line 2: sh cannot run inside a script', None),
    ('sh /runin.txt', 'script: line 1: run cannot run inside a script', None),
    ('sh /editin.txt', 'script: line 1: edit cannot run inside a script', None),
    ('sh /nope', 'sh: no such file /nope', None),
    ('sh /dir', 'sh: is a directory /dir', None),
    ('sh /empty.txt', 'script /empty.txt: 0 commands, 0 failed', None),
    ('sh /big.txt', 'sh: script too large /big.txt (limit 65536 bytes)', None),
    ('echo alive', 'alive', None),
]
PARTS = {'run': RUN_STEPS, 'refuse': REFUSE_STEPS}


def package_iso_fixture(d, kernel, uush, hi):
    tree = d/'isotree'; stage = d/'isostage'
    (tree/'boot/grub').mkdir(parents=True); (stage/'bin').mkdir(parents=True)
    for f in (sb.ROOT/'kernel/ramdisk').rglob('*'):
        if f.is_file():
            dest = stage/f.relative_to(sb.ROOT/'kernel/ramdisk')
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, dest)
    (stage/'long.txt').write_text(''.join('line%02d\n' % i for i in range(1, 21)))
    # a full run: four commands, and the count in the closing line is the
    # count of command lines, so a skipped line would show up as 3
    (stage/'s.txt').write_text('echo alpha\nwrite /s2.txt beta\ncat /s2.txt\nls /\n')
    # a line that is not a command stops the run: `mustard` is the line after
    # it, so its absence proves the rest never ran
    (stage/'bad.txt').write_text('echo one\nbogus\necho mustard\necho four\n')
    # a command that exists but refuses stops the run just the same
    (stage/'fail.txt').write_text('echo one\ncat /nope\necho mustard\n')
    # exit stops the script, not the shell
    (stage/'ex.txt').write_text('echo one\nexit\necho mustard\n')
    # blank lines and comments are skipped, and they do not count as commands
    (stage/'all.txt').write_text('\n'.join(['# every command once'] + ALL_LINES + ['', '# end']) + '\n')
    (stage/'nest.txt').write_text('echo one\nsh /s.txt\necho mustard\n')
    (stage/'runin.txt').write_text('run /bin/hi\necho mustard\n')
    (stage/'editin.txt').write_text('edit /x.txt\necho mustard\n')
    (stage/'empty.txt').write_text('')
    (stage/'dir').mkdir()
    (stage/'big.txt').write_text('#' * 70000 + '\n')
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
    with tempfile.TemporaryDirectory(prefix='shellscript-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); _, kernel_usb, uush, hi = sb.build(d, ir)
        iso = package_iso_fixture(d, kernel_usb, uush, hi)
        chosen = PARTS[part]
        steps = [(c, e if e else 'sh> ') for c, e, _ in chosen] + [('exit', 'shell exit 0')]
        text = sd.boot(d, sb.USB_INPUT + ['-cdrom', str(iso), '-boot', 'd'], steps, 'script')
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        for want in [x for _, _, x in chosen if x]:
            assert want in lines, (want, text[-2500:])
        if part == 'run':
            # the full run printed every command's own output in order
            assert 'beta' in lines and 'gamma' in lines, text[-2500:]
            # a partial run never looks like a full one: the line after the
            # refusal is absent and the success sentence was never printed
            assert 'mustard' not in lines, text[-2500:]
            for name in ('bad', 'fail', 'ex'):
                assert not any(l.startswith('script /%s.txt:' % name) for l in lines), (name, text[-2500:])
            # the pager has nobody to press Enter, so the whole file prints
            assert 'line20' in lines, text[-2500:]
            assert not any(l.startswith('--- more') for l in lines), text[-2500:]
            # the only unknown command is the one /bad.txt asked for: no
            # branch of the dispatch fell through into the next one
            assert [l for l in lines if l.startswith('unknown command')] == ['unknown command: bogus'], text[-2500:]
        if part == 'refuse':
            # a refusal stops the line that held it, so nothing after it ran
            assert 'mustard' not in lines, text[-2500:]
            # the only full-run sentence is the empty script's: every
            # refusal above stopped before its script could finish
            assert [l for l in lines if l.endswith('commands, 0 failed')] == [
                'script /empty.txt: 0 commands, 0 failed'], text[-2500:]
        assert 'EXC ' not in text
        ev = os.environ.get('HS_SHELL_SCRIPT_EVIDENCE')
        if ev:
            dest = Path(ev)/('ir' if ir else 'ast')/part; dest.mkdir(parents=True, exist_ok=True)
            for n in ('script.ppm', 'serial', 'qemu.stderr'): shutil.copyfile(d/n, dest/n)
    print('ok shell script', 'ir' if ir else 'ast', part)


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    parts = list(PARTS)
    if '--steps' in sys.argv: parts = [sys.argv[sys.argv.index('--steps')+1]]
    for ir in backends:
        for part in parts: run(ir, part)
    print(f'{len(backends)*len(parts)}/{len(backends)*len(parts)} shell script gates')
