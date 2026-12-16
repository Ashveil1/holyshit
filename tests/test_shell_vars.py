#!/usr/bin/env python3
"""Shell variables and script arguments (B47).

NAME=value as a whole line sets a variable in the shell's own Dict; $NAME and
$1..$9 are substituted in the words of a command line. There is no second
language here: the table is the language's Dict and the substitution is one
pass over the words splitq already produced.

Three parts:

  vars    set, use, reassign; quotes change nothing (there is no field
          splitting); an unset name stays exactly as typed so a literal $
          needs no escape; `write /f a=b` keeps its two arguments
  args    sh FILE ARG... passes arguments, read as $1..$9, and a missing
          argument is empty rather than an error
  safety  a value that contains `>` or `|` cannot become an operator, because
          substitution runs after the pipe and operator parse. This is the
          whole safety story for substitution, so it is an assertion here: no
          file appears, no redirect message, no pipe refusal.

The safety part is why the order in runline matters, and it fails loudly if
anyone ever moves substitution before the parse.
"""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd
import test_shell_shift  # noqa: F401  (extends the sendkey map with shifted keys)

VARS_STEPS = [
    ('A=one', None),
    ('echo $A', 'one'),
    ('B=$A-two', None),
    ('echo $B', 'one-two'),
    ('echo "$A" and $A', 'one and one'),
    ('echo $NOPE', '$NOPE'),
    ('echo $$', '$'),
    ('grep $A /s.txt', 'one'),
    ('A=two', None),
    ('echo $A', 'two'),
    ('write /w a=b', 'wrote /w'),
    ('cat /w', 'a=b'),
]
ARGS_STEPS = [
    ('sh /args.txt alpha beta', 'startalphaend'),
    ('sh /args.txt alpha', 'twoend'),
    ('A=one', None),
    ('sh /args.txt $A', 'startoneend'),
]
SAFETY_STEPS = [
    ('T=a>b', None),
    ('P=x|y', None),
    ('echo $T', 'a>b'),
    ('echo $P', 'x|y'),
    ('ls /b', 'ls: no such dir /b'),
    ('echo $T > /f', None),
    ('cat /f', 'a>b'),
]
PARTS = {'vars': VARS_STEPS, 'args': ARGS_STEPS, 'safety': SAFETY_STEPS}


def package_iso_fixture(d, kernel, uush, hi):
    tree = d/'isotree'; stage = d/'isostage'
    (tree/'boot/grub').mkdir(parents=True); (stage/'bin').mkdir(parents=True)
    for f in (sb.ROOT/'kernel/ramdisk').rglob('*'):
        if f.is_file():
            dest = stage/f.relative_to(sb.ROOT/'kernel/ramdisk')
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, dest)
    (stage/'s.txt').write_text('one\ntwo\nthree\n')
    (stage/'args.txt').write_text('echo start$1end\necho two$2end\n')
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
    with tempfile.TemporaryDirectory(prefix='shellvars-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); _, kernel_usb, uush, hi = sb.build(d, ir)
        iso = package_iso_fixture(d, kernel_usb, uush, hi)
        chosen = PARTS[part]
        steps = [(c, e if e is not None else 'sh> ') for c, e in chosen]
        steps.append(('exit', 'shell exit 0'))
        text = sd.boot(d, sb.USB_INPUT + ['-cdrom', str(iso), '-boot', 'd'], steps, 'vars')
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        for want in [e for _, e in chosen if e]:
            assert want in lines, (want, text[-2500:])
        if part == 'safety':
            # the value never became structure: no file, no redirect message,
            # no pipe refusal anywhere in the session
            assert 'redirect:' not in text, text[-2500:]
            assert 'pipes are not supported' not in text, text[-2500:]
            assert 'ls: no such dir /b' in lines, text[-2500:]
        if part == 'vars':
            # an unset name stays literal, so nothing became an empty word
            assert '$NOPE' in lines, text[-2500:]
            assert 'a=b' in lines, text[-2500:]
        if part == 'args':
            # a missing argument is empty, not the literal $2
            assert '$2' not in text, text[-2500:]
        assert 'EXC ' not in text
        ev = os.environ.get('HS_SHELL_VARS_EVIDENCE')
        if ev:
            dest = Path(ev)/('ir' if ir else 'ast')/part; dest.mkdir(parents=True, exist_ok=True)
            for n in ('vars.ppm', 'serial', 'qemu.stderr'): shutil.copyfile(d/n, dest/n)
    print('ok shell vars', 'ir' if ir else 'ast', part)


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    parts = list(PARTS)
    if '--steps' in sys.argv: parts = [sys.argv[sys.argv.index('--steps')+1]]
    for ir in backends:
        for part in parts: run(ir, part)
    print(f'{len(backends)*len(parts)}/{len(backends)*len(parts)} shell vars gates')
