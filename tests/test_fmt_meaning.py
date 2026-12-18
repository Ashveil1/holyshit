#!/usr/bin/env python3
"""The formatter must not change what a program does (fmt round-trip, by value).

The canonical-form check proves the formatter's output is stable; this proves it
is the same program. Each case is a small program, run through interp.py as
written and again as fmt.py re-emits it, and the two runs must agree on stdout
and on the exit code - including the cases where the run traps.

Trapping is the reason this gate exists rather than a prettiness argument. This
language traps on tagged-Int overflow (exit 97), so `a + (b - c)` and
`a + b - c` are not interchangeable: with a=-1, b=MAX, c=-1 the first traps in
the inner subtraction and the second returns MAX. Even `a + (b + c)` is not
safe to flatten - a=MAX, b=1, c=-1 returns MAX as written and traps flattened -
so a formatter that drops those parentheses changes which programs die. The same
holds for `*` with `%` or `/`: `a * (b % c)` is 7 and `a * b % c` is 3 for
7, 9, 4, which is a wrong answer rather than a crash.

Only `&`, `|` and `^` are both associative and trap-free, so those are the only
operators whose right operand may be flattened.
"""
import os, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
MAX = 2305843009213693951  # 2**61 - 1, the 62-bit Int ceiling

# (name, program text). Every case is a program interp.py can run to a result,
# a value or a trap.
CASES = [
    ('mul-then-mod', f'a = 7\nb = 9\nc = 4\nx = a * (b % c)\nprint x\n'),
    ('mul-then-div', f'a = 7\nb = 9\nc = 4\nx = a * (b / c)\nprint x\n'),
    ('plus-then-minus', f'a = 7\nb = 9\nc = 4\nx = a + (b - c)\nprint x\n'),
    ('plus-then-plus', f'a = 7\nb = 9\nc = 4\nx = a + (b + c)\nprint x\n'),
    ('minus-then-minus', f'a = 7\nb = 9\nc = 4\nx = a - (b - c)\nprint x\n'),
    ('minus-then-plus', f'a = 7\nb = 9\nc = 4\nx = a - (b + c)\nprint x\n'),
    ('div-then-div', f'a = 100\nb = 9\nc = 2\nx = a / (b / c)\nprint x\n'),
    ('mod-then-mod', f'a = 100\nb = 9\nc = 4\nx = a % (b % c)\nprint x\n'),
    ('shift-then-or', f'a = 1\nb = 2\nc = 3\nx = a << 11 | (b << 5) | c\nprint x\n'),
    ('or-then-and', f'a = 12\nb = 10\nc = 3\nx = a | (b & c)\nprint x\n'),
    ('and-then-or', f'a = 12\nb = 10\nc = 3\nx = a & (b | c)\nprint x\n'),
    ('or-then-or', f'a = 12\nb = 10\nc = 3\nx = a | (b | c)\nprint x\n'),
    ('xor-then-or', f'a = 12\nb = 10\nc = 3\nx = a ^ (b | c)\nprint x\n'),
    ('shift-then-shift', f'a = 64\nb = 2\nc = 3\nx = a << (b << c)\nprint x\n'),
    ('mul-then-plus', f'a = 7\nb = 9\nc = 4\nx = a * (b + c)\nprint x\n'),
    ('plus-then-mul', f'a = 7\nb = 9\nc = 4\nx = a + (b * c)\nprint x\n'),
    # The trap cases: the two groupings disagree about whether the program dies.
    ('trap-inner-minus', f'a = -1\nb = {MAX}\nc = -1\nx = a + (b - c)\nprint x\n'),
    ('trap-outer-plus', f'a = {MAX}\nb = 1\nc = -1\nx = a + (b + c)\nprint x\n'),
    ('trap-inner-plus', f'a = -1\nb = {MAX}\nc = 1\nx = a + (b + c)\nprint x\n'),
]


def run(path):
    r = subprocess.run([sys.executable, str(ROOT/'interp.py'), str(path)],
                       capture_output=True, text=True)
    return r.returncode, r.stdout


def one(name, program, d):
    src = d/(name+'.holy'); src.write_text(program)
    fmt = subprocess.run([sys.executable, str(ROOT/'fmt.py'), str(src)],
                         capture_output=True, text=True)
    assert fmt.returncode == 0, (name, fmt.stderr)
    out = d/(name+'.fmt.holy'); out.write_text(fmt.stdout)
    again = subprocess.run([sys.executable, str(ROOT/'fmt.py'), str(out)],
                           capture_output=True, text=True)
    assert again.stdout == fmt.stdout, (name, 'formatter is not idempotent')
    a = run(src); b = run(out)
    assert a == b, (name, 'formatted program behaves differently', a, b, fmt.stdout)
    return a


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='fmtmeaning-') as t:
        d = Path(t)
        trapped = 0
        for name, program in CASES:
            code, _ = one(name, program, d)
            if code != 0:
                trapped += 1
        # the trap cases have to actually trap, or the gate proves nothing there
        assert trapped >= 2, f'only {trapped} cases trapped; the overflow cases stopped testing'
        print(f'ok   fmt meaning: {len(CASES)} programs, {trapped} of them trapping, identical before and after')
