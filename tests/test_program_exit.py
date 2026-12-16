#!/usr/bin/env python3
"""A program's exit code, and the shell line that carries it.

exit(code) stops the program with a code in 0..255, from anywhere including a
nested call. An uncaught runtime error exits 70, and the shell says so:
`program exit NAME 70 (runtime error)`, next to the plain `program exit NAME 1`
for a program that chose 1. The four programs run in one booted session, so the
codes are asserted against each other rather than one at a time, on both
backends (AST and IR).

Also asserted here: a freestanding kernel build refuses the builtin by name,
because a kernel has no process to exit.
"""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd

from x64gen import build_x64, build_xkernel

# one program per code, written to be unambiguous in a booted session
PROGRAMS = {
    'ex0': 'print "zero"\nexit(0)\nprint "unreachable after exit(0)"\n',
    'ex1': 'print "one"\nexit(1)\nprint "unreachable after exit(1)"\n',
    'exn': ('def inner(c):\n  exit(c)\n'
            'def outer():\n  inner(2)\n'
            'print "nested"\nouter()\nprint "unreachable after exit(2)"\n'),
    'crash': 'print "before the crash"\nprint 1 / 0\nprint "unreachable"\n',
}

STEPS = [
    ('run /bin/ex0', 'program exit /bin/ex0 0'),
    ('run /bin/ex1', 'program exit /bin/ex1 1'),
    ('run /bin/exn', 'program exit /bin/exn 2'),
    ('run /bin/crash', 'program exit /bin/crash 70 (runtime error)'),
    ('echo alive after four programs', 'alive after four programs'),
    ('exit', 'shell exit 0'),
]


def package(d, kernel, uush, hi, exes):
    # the reference tree, plus the four programs under /bin
    tree = d/'isotree'; stage = d/'isostage'
    (tree/'boot/grub').mkdir(parents=True); (stage/'bin').mkdir(parents=True)
    for f in (sb.ROOT/'kernel/ramdisk').rglob('*'):
        if f.is_file():
            dest = stage/f.relative_to(sb.ROOT/'kernel/ramdisk')
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, dest)
    shutil.copyfile(uush, stage/'bin/uush'); shutil.copyfile(hi, stage/'bin/hi')
    for name, exe in exes.items():
        shutil.copyfile(exe, stage/'bin'/name)
    subprocess.run([sys.executable, str(sb.ROOT/'scripts/mkramdisk.py'), str(stage),
                    str(tree/'boot/ramdisk.krfs')], check=True, capture_output=True)
    shutil.copyfile(kernel, tree/'boot/kernel.elf')
    (tree/'boot/grub/grub.cfg').write_text(sb.GRUB_CFG)
    cmd = ['grub-mkrescue', '-o', str(d/'shell.iso'), str(tree)]
    if os.environ.get('HS_TEST_GRUB_DIR'):
        cmd[1:1] = ['-d', os.environ['HS_TEST_GRUB_DIR']]
    subprocess.run(cmd, check=True, capture_output=True, timeout=120)
    return d/'shell.iso'


def build_programs(d):
    exes = {}
    for name, src in PROGRAMS.items():
        path = d/f'{name}.holy'
        path.write_text(src)
        exe = d/name
        assert build_x64(str(path), str(exe)) == 0, name
        exes[name] = exe
    return exes


def run(ir):
    label = 'ir' if ir else 'ast'
    with tempfile.TemporaryDirectory(prefix=f'progexit-{label}-') as t:
        d = Path(t)
        kernel, _, uush, hi = sb.build(d, ir)
        exes = build_programs(d)
        iso = package(d, kernel, uush, hi, exes)
        text = sd.boot(d, ['-cdrom', str(iso), '-boot', 'd'], STEPS, 'exit')
        # the four lines in one session, in order, each naming its own code
        for cmd, want in STEPS[:4]:
            assert text.count(want) == 1, (label, cmd, want, text[-1500:])
        # a program that exited did not go on to run its next line
        for dead in ('unreachable after exit(0)', 'unreachable after exit(1)',
                     'unreachable after exit(2)', 'before the crash'):
            if dead == 'before the crash':
                assert text.count(dead) == 1, (label, dead, text[-1500:])
            else:
                assert dead not in text, (label, dead, text[-1500:])
        # 1 and 70 read differently, which is the point of the annotation
        assert 'program exit /bin/ex1 1 (runtime error)' not in text, text[-1500:]
        ev = os.environ.get('HS_PROGRAM_EXIT_EVIDENCE')
        if ev:
            dest = Path(ev)/label; dest.mkdir(parents=True, exist_ok=True)
            for n in ('run.ppm', 'serial', 'qemu.stderr'):
                shutil.copyfile(d/n, dest/n)
    print('ok program exit codes', label)


def refuse_freestanding():
    # a kernel build cannot call exit: the subset refusal names the reason
    with tempfile.TemporaryDirectory(prefix='progexit-kx-') as t:
        d = Path(t)
        src = d/'kx.holy'
        # no `def main()` here: a freestanding build enters at the top level,
        # and a gate that embeds a main() must call it (test_gate_selfcheck)
        src.write_text('print 1\nexit(1)\n')
        r = subprocess.run([sys.executable, '-c',
                            'import sys; sys.path.insert(0, %r);'
                            'from x64gen import build_xkernel;'
                            'sys.exit(build_xkernel(%r, %r, ir_backend=False))'
                            % (str(sb.ROOT), str(src), str(d/'kx.elf'))],
                           capture_output=True, text=True, timeout=300)
        assert r.returncode != 0, ('freestanding accepted exit()', r.stdout[-800:])
        assert 'a freestanding kernel has no process to exit' in r.stderr, r.stderr[-800:]
    print('ok freestanding refuses exit by name')


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv:
        backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    for ir in backends:
        run(ir)
    refuse_freestanding()
    print(f'{len(backends)}/{len(backends)} program exit gates')
