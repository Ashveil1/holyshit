#!/usr/bin/env python3
"""The formatter may not drop parentheses that decide whether a program traps.

This language traps on tagged-Int overflow, so `a + (b - c)` and `a + b - c` are
not the same program: with a = -1, b = 2^61-1, c = -1 the first traps ("Int
outside the 62-bit range") and the second returns MAX. A formatter that
flattens it turns a program that dies into one that prints a number, silently,
in a diff that looks like tidying.

selfhost/fmtlib.holy used to flatten `+` and `*` right operands at equal
precedence. fmt.py never did - its _side() keeps the parentheses for every
operator except the associative, trap-free `&`, `|`, `^` - so the two
formatters disagreed on `a + (b - c)`, and the port was the one that was wrong.

The case is behavioural, not textual: each source is formatted, and both the
original and the formatted text are run, with the outcome (the value, or the
error) compared. A formatter that keeps meaning can print either shape; one
that changes meaning cannot pass.

Shapes: equal-precedence right operands for every arithmetic operator, the
associative bitwise ones that may legitimately flatten, and the trap case
itself.
"""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import interp
from x64gen import build_x64

MAX = 2305843009213693951  # 2^61-1, the largest safe Int

CASES = [
    ("sub under add",     "a = 5\nb = 9\nc = 4\nprint a + (b - c)\n"),
    ("add under sub",     "a = 5\nb = 9\nc = 4\nprint a - (b + c)\n"),
    ("sub under sub",     "a = 5\nb = 9\nc = 4\nprint a - (b - c)\n"),
    ("div under mul",     "a = 5\nb = 9\nc = 4\nprint a * (b / c)\n"),
    ("mul under div",     "a = 100\nb = 9\nc = 4\nprint a / (b * c)\n"),
    ("mod under add",     "a = 5\nb = 9\nc = 4\nprint a + (b % c)\n"),
    # the trap: as written this dies, flattened it prints MAX
    ("trap under add",    "a = -1\nb = %d\nc = -1\nprint a + (b - c)\n" % MAX),
    ("trap under mul",    "a = 2\nb = %d\nc = 2\nprint a * (b * c)\n" % MAX),
    # associative and trap-free: flattening is allowed, and the value must not move
    ("bitand chain",      "a = 6\nb = 3\nc = 5\nprint a & (b & c)\n"),
    ("bitor chain",       "a = 6\nb = 3\nc = 5\nprint a | (b | c)\n"),
    ("bitxor chain",      "a = 6\nb = 3\nc = 5\nprint a ^ (b ^ c)\n"),
    # already flat: the formatter must not invent parentheses either
    ("flat add sub",      "a = 5\nb = 9\nc = 4\nprint a + b - c\n"),
    ("flat mul div",      "a = 100\nb = 9\nc = 4\nprint a * b / c\n"),
]

fails = 0
total = 0


def check(name, got, want):
    global fails, total
    total += 1
    if got == want:
        print("ok   %s" % name)
    else:
        fails += 1
        print("FAIL %s: got %r want %r" % (name, got, want))


def outcome(src, path):
    """The program's value, or the error it dies with."""
    interp.reset_parse_state()
    prog = interp.parse_program(src, path=path)
    benv = interp.Env()
    for n, fn in interp.BUILTINS.items():
        benv.vars[n] = interp.HSBuiltin(n, fn)
    env = interp.Env(parent=benv, basedir=str(Path(path).parent))
    env.gbase = env
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            interp.ex_body(prog, env)
        return ("value", out.getvalue().strip())
    except interp.HSErr as e:
        return ("error", e.msg)
    except interp.HSOvf:
        return ("error", "Int outside the 62-bit range")


def main():
    tmp = Path(tempfile.mkdtemp(prefix="hs-fmtparen-"))
    exe = tmp / "fmths"
    with contextlib.redirect_stdout(io.StringIO()):
        rc = build_x64(str(ROOT / "selfhost" / "fmt.holy"), str(exe))
    if rc != 0:
        print("FAIL build selfhost/fmt.holy")
        return 1

    for name, src in CASES:
        p = tmp / (name.replace(" ", "_") + ".holy")
        p.write_text(src, encoding="utf-8")
        before = outcome(src, str(p))
        r = subprocess.run([str(exe), str(p)], capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            check("formats %s" % name, r.stderr.strip()[:60], "")
            continue
        formatted = r.stdout
        check("%s: the formatted program means the same" % name,
              outcome(formatted, str(p)), before)

    # the trap case is the reason the rule exists: prove the two spellings
    # really do differ, so the case above is not passing on a coincidence
    trap = dict(CASES)["trap under add"]
    flat = trap.replace("a + (b - c)", "a + b - c")
    check("the written form traps", outcome(trap, str(tmp / "x.holy"))[0], "error")
    check("the flattened form returns a value", outcome(flat, str(tmp / "y.holy")),
          ("value", str(MAX)))

    print("%d/%d formatter paren gates" % (total - fails, total))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
