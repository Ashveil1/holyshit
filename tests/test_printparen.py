#!/usr/bin/env python3
"""`print (expr) trailing` is refused by both parsers, and the leftover never runs.

interp.py and selfhost/parselib.holy both returned as soon as they closed the
parenthesized argument list, so whatever followed on the line was parsed as the
next statement. That gave one shape three outcomes:

  print (1+2)*3      already an error: `*` cannot start an expression
  print (1+2)-3      prints 3: `-3` parses as a statement, the subtraction is gone
  print (a) - f()    prints a and runs f(): the value is dropped, the side effect stays

The last one is the reason this is a refusal and not a re-association: a program
that prints something plausible while a side effect runs and its result is
thrown away has no visible symptom.

Both parsers now require the statement to end after the `)`. The cases are
behavioural: each source is run through interp, and compiled by the hosted seed
(whose parser is parselib.holy), and the outcome is compared - a refusal that
names print, or the value the positive controls still print. The positive
controls are checked first, so a seed that stopped compiling anything cannot
make the refusal cases pass.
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

SEED = ROOT / "bootstrap" / "hs-hosted-x86_64"
ENV = dict(os.environ, HSPATH=str(ROOT / "selfhost") + ":" + str(ROOT / "selfhost" / "be"),
           HSROOT=str(ROOT))

REFUSED = [
    ("trailing star", "print (1+2)*3\n"),
    ("trailing minus", "print (1+2)-3\n"),
    ("trailing plus", "print (1+2) + 3\n"),
    ("trailing number", "print (1+2) 3\n"),
    ("trailing identifier", "a = 1\nprint (a) a\n"),
    ("trailing call", 'def f():\n  print "SIDE"\n  return 1\nprint (1+2) - f()\n'),
]

ACCEPTED = [
    ("parens alone", "print (1+2)\n", "3\n"),
    ("arg list", "print (1, 2)\n", "1 2\n"),
    ("arithmetic inside", "print ((1+2)*3)\n", "9\n"),
    ("no parens", "print 1 + 2\n", "3\n"),
    ("empty parens", "print ()\n", "\n"),
    ("assignment unaffected", "x = (1+2)-3\nprint x\n", "0\n"),
]

fails = 0
total = 0


def check(name, cond, detail=""):
    global fails, total
    total += 1
    if cond:
        print("ok   %s" % name)
    else:
        fails += 1
        print("FAIL %s %s" % (name, detail))


def run_interp(src, path):
    interp.reset_parse_state()
    prog = interp.parse_program(src, path=str(path))
    benv = interp.Env()
    for n, fn in interp.BUILTINS.items():
        benv.vars[n] = interp.HSBuiltin(n, fn)
    env = interp.Env(parent=benv, basedir=str(Path(path).parent))
    env.gbase = env
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        interp.ex_body(prog, env)
    return out.getvalue()


def interp_outcome(src, path):
    try:
        return run_interp(src, path), None
    except interp.HSErr as ex:
        return None, str(ex)


def compile_and_run(src, d, name):
    p = Path(d) / (name + ".holy")
    p.write_text(src)
    exe = Path(d) / (name + ".out")
    r = subprocess.run([str(SEED), str(p), str(exe)], capture_output=True, text=True, env=ENV, timeout=120)
    if r.returncode != 0:
        return None, r.stderr
    run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=120)
    return run.stdout, None


d = tempfile.mkdtemp()

# positive controls first: a seed that cannot compile anything must not make
# the refusal cases look right
for name, src, want in ACCEPTED:
    got, err = interp_outcome(src, Path(d) / "acc.holy")
    check("interp accepts: " + name, err is None and got == want, "got %r err %r" % (got, err))
for name, src, want in ACCEPTED:
    got, err = compile_and_run(src, d, "acc_" + name.replace(" ", "_"))
    check("seed accepts: " + name, err is None and got == want, "got %r err %r" % (got, (err or "")[:80]))

for name, src in REFUSED:
    got, err = interp_outcome(src, Path(d) / "ref.holy")
    ok = err is not None and "after print (...)" in err
    check("interp refuses: " + name, ok, "got %r err %r" % (got, err))
    check("interp runs nothing: " + name, got is None or "SIDE" not in got, "printed %r" % (got,))
for name, src in REFUSED:
    got, err = compile_and_run(src, d, "ref_" + name.replace(" ", "_"))
    ok = err is not None and "after print (...)" in err
    check("seed refuses: " + name, ok, "out %r err %r" % (got, (err or "")[:80]))

print("%d/%d passed" % (total - fails, total))
sys.exit(1 if fails else 0)
