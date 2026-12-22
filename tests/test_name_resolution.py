#!/usr/bin/env python3
"""A name nothing defines is refused when the program is built (B70).

Until now an unresolved name was not an error anywhere: `hs check` said "ok",
`hs build` exited 0 and produced a binary, and the program failed only if the
line that used the name ever ran - "error: unknown variable 'helpr' at line 3",
at run time, on both routes. A typo in a branch nobody exercises shipped.

The scan already walks every reachable module without executing it, and it
already resolves each reference against locals, module scope, imports and
builtins; the one thing it did with a miss was shrug, because a module-level
assignment may still follow the use in the file. So the miss is recorded during
the scan and settled once the whole program has been read, when there is no
excuse left. The error says the file, the line, the name and what was looked at.

The last two cases are the ones that matter for trust: every program already in
the tree still passes the check, and the biggest real program still builds.
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TIMEOUT = 120

fails = 0
total = 0


def check(label, got, want):
    global fails, total
    total += 1
    if got == want:
        print("ok   %s" % label)
    else:
        fails += 1
        print("FAIL %s: got %r want %r" % (label, got, want))


def run(argv, **kw):
    env = dict(os.environ, HSPATH=str(ROOT))
    env.update(kw.pop("env", {}))
    return subprocess.run(argv, capture_output=True, text=True, env=env,
                          timeout=TIMEOUT, **kw)


TMP = Path(tempfile.mkdtemp(prefix="name-res-"))


def source(name, text):
    p = TMP / name
    p.write_text(text, encoding="utf-8")
    return p


TYPO = source("typo.holy", "def helper(n):\n  return n * 2\nprint helpr(3)\n")

# 1. the build refuses it, and says where and what it looked at
b = run([sys.executable, str(ROOT / "hs.py"), "build", str(TYPO),
         "-o", str(TMP / "typo.bin")])
check("the build refuses a name nothing defines", b.returncode != 0, True)
check("the refusal names the name", "'helpr'" in b.stderr, True)
check("the refusal names the file", str(TYPO) in b.stderr, True)
check("the refusal names the line", "line 3" in b.stderr, True)
check("the refusal says what was looked at",
      all(w in b.stderr for w in ("local", "module-level", "import", "builtin")),
      True)
check("the build produced no binary", (TMP / "typo.bin").exists(), False)

# 2. check refuses it too, with the same text
c = run([sys.executable, str(ROOT / "hs.py"), "check", str(TYPO)])
check("check refuses it", c.returncode, 1)
check("check and build say the same thing", c.stderr.strip() in b.stderr.strip(), True)

# 3. the interpreter is unchanged: it is a run-time error there, as before
i = run([sys.executable, str(ROOT / "interp.py"), str(TYPO)])
check("the interpreter still reports it at run time", i.returncode, 70)
check("the interpreter still says unknown variable",
      "unknown variable 'helpr'" in i.stdout + i.stderr, True)

# 4. what the check must NOT refuse: a name assigned after its use, a function
#    defined after its use, a closure, a class, a lambda, a loop variable, a
#    handler binding and a global - all of them resolve, just later or elsewhere.
ACCEPTED = {
    "assigned_later.holy": "print later\nlater = 3\n",
    "def_after_use.holy": "print f()\ndef f():\n  return 1\n",
    "closure.holy": ("def f():\n  x = 1\n  def g():\n    return x\n  return g\n"
                     "print f()()\n"),
    "class.holy": "class A:\n  def m(self):\n    return 1\na = A()\nprint a.m()\n",
    "lambda.holy": "f = lambda x: x + 1\nprint f(1)\n",
    "loop_and_handler.holy": ("total = 0\nfor i in range(3):\n  total = total + i\n"
                              "try:\n  raise \"e\"\nexcept as err:\n  print err\n"
                              "print total\n"),
    "global.holy": "q = 0\ndef bump():\n  global q\n  q = q + 1\nbump()\nprint q\n",
    "imported.holy": "import std.str\nprint std.str.trim(\"  x  \")\n",
}
refused = []
for name, text in ACCEPTED.items():
    p = source(name, text)
    r = run([sys.executable, str(ROOT / "hs.py"), "check", str(p)])
    if r.returncode != 0:
        refused.append((name, (r.stdout + r.stderr).strip()[:160]))
check("names that resolve later or elsewhere are still accepted", refused, [])

# 5. kernel builtins are names of this language, not unknowns
kmb = run([sys.executable, str(ROOT / "hs.py"), "check",
           str(ROOT / "kernel" / "kmb.holy")],
          env={"HSPATH": os.pathsep.join([str(ROOT), str(ROOT / "kernel"),
                                          str(ROOT / "selfhost"),
                                          str(ROOT / "selfhost" / "be")])})
check("a kernel source still checks (its builtins are defined names)",
      kmb.returncode, 0)

# 6. the tree still checks: every example, every eval reference solution, and
#    the two real agent programs
tree = (sorted((ROOT / "examples").glob("*.holy"))
        + sorted((ROOT / "evals" / "ref").glob("*.holy"))
        + [ROOT / "agent" / "corpusdrv.holy", ROOT / "agent" / "repl.holy"])
bad = []
for p in tree:
    r = run([sys.executable, str(ROOT / "hs.py"), "check", str(p)])
    if r.returncode != 0:
        bad.append((p.name, (r.stdout + r.stderr).strip()[:160]))
check("every program already in the tree still passes the check", bad, [])
check("the sweep actually looked at the tree", len(tree) >= 55, True)

# 7. and the biggest real program still builds end to end
big = run([sys.executable, str(ROOT / "hs.py"), "build",
           str(ROOT / "agent" / "repl.holy"), "-o", str(TMP / "repl")])
check("the biggest real program still builds", big.returncode, 0)

print("%d/%d name-resolution gates" % (total - fails, total))
sys.exit(1 if fails else 0)
