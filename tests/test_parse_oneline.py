#!/usr/bin/env python3
"""One line holds one statement: refused by both parsers, in the same words.

`exit 3` looks like a call and is not one. Without parentheses the parser reads
two expressions sharing the line - `exit` (the builtin, as a value) and `3` -
and throws both away, so the program runs, returns 0 and never exits. That is
the failure this stack keeps finding: a program that reports success and did
not do what it says. A second bare expression on a line is almost always a
mistake, so the parser now refuses it, naming the line and both statements.

Two parsers have to agree or the rule is only true on some routes: interp.py
and selfhost/parselib.holy, which the LSP, the checker and the self-hosted
compiler all parse through. This case runs each source through both and
requires the same refusal words, and requires the shapes that are legal to stay
legal on both - a rule that also refuses something correct is not a fix.

The corpus is what makes the rule safe to add: every .holy file in the repo was
parsed with the rule in place before it landed (562 files, 557 parse clean,
including all 22 agent programs and all 42 selfhost/be files; the one file that
changes, tests/t_printparen.holy, already fails to parse today with a different
message and nothing references it).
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
from x64gen import build_x64

REFUSED = [
    ("exit 3\n", "two statements on one line: 'exit' and 3 at line 1"),
    ("f x\n", "two statements on one line: 'f' and 'x' at line 1"),
    ("1 2\n", "two statements on one line: 1 and 2 at line 1"),
    ('print "a" "b"\n', "two statements on one line: 'print' and 'b' at line 1"),
    ("x = 1 y = 2\n", "two statements on one line: 'x' and 'y' at line 1"),
    ("pass pass\n", "two statements on one line: 'pass' and 'pass' at line 1"),
]

# A token that cannot begin a statement is a broken first statement, not a
# second one: `print (1+2)*3` keeps the parser's own "expression expected"
# rather than being reported as two statements. Both parsers say so.
BROKEN_OPERATOR = [
    # #623 gives this its own diagnostic: the parenthesized print form takes
    # the whole argument list, so trailing operators are refused by name rather
    # than as a stray expression. Both parsers say these words.
    ("print (1+2)*3\n",
     "unexpected '*' after print (...): the parentheses take the whole argument list, "
     "so put the rest inside them"),
]

ACCEPTED = [
    "x = 1\n",
    'print "a"\n',
    "def f(a):\n  return a\nprint f(3)\n",
    'if true:\n  print 1\nelse:\n  print 2\nprint 3\n',
    "while false:\n  break\nprint 1\n",
    "for i in [1]:\n  print i\nprint 2\n",
    "try:\n  print 1\nexcept as e:\n  print 2\nprint 3\n",
    "class C:\n  def m(self):\n    pass\nprint 1\n",
    'print "a", "b"\n',
    "x = 1\nprint x\n",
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


def main():
    tmp = Path(tempfile.mkdtemp(prefix="hs-oneline-"))
    exe = tmp / "parsehs"
    with contextlib.redirect_stdout(io.StringIO()):
        rc = build_x64(str(ROOT / "selfhost" / "parse.holy"), str(exe))
    if rc != 0:
        print("FAIL build selfhost/parse.holy")
        return 1

    env = dict(os.environ, HSROOT=str(ROOT),
               HSPATH=os.pathsep.join([str(ROOT), str(ROOT / "selfhost"), str(ROOT / "selfhost" / "be")]))
    for src, words in REFUSED:
        p = tmp / "prog.holy"
        p.write_text(src, encoding="utf-8")
        host = subprocess.run([sys.executable, str(ROOT / "interp.py"), str(p)],
                              capture_output=True, text=True, env=env)
        port = subprocess.run([str(exe), str(p)], capture_output=True, text=True, env=env)
        check("host refuses %r" % src.strip(), (host.returncode, words in host.stderr), (70, True))
        # parse.holy prints "error: <words>" to stdout and then raises
        check("port refuses %r" % src.strip(), (port.returncode != 0, words in port.stdout),
              (True, True))
        check("same words for %r" % src.strip(),
              host.stderr.strip(), "error: " + words)

    for src, words in BROKEN_OPERATOR:
        p = tmp / "prog.holy"
        p.write_text(src, encoding="utf-8")
        host = subprocess.run([sys.executable, str(ROOT / "interp.py"), str(p)],
                              capture_output=True, text=True, env=env)
        port = subprocess.run([str(exe), str(p)], capture_output=True, text=True, env=env)
        check("host keeps the operator error for %r" % src.strip(),
              (host.returncode, words in host.stderr), (70, True))
        check("port keeps the operator error for %r" % src.strip(),
              (port.returncode != 0, words in port.stdout), (True, True))
        check("not reported as two statements for %r" % src.strip(),
              "two statements" in host.stderr, False)

    for src in ACCEPTED:
        p = tmp / "prog.holy"
        p.write_text(src, encoding="utf-8")
        host = subprocess.run([sys.executable, str(ROOT / "interp.py"), str(p)],
                              capture_output=True, text=True, env=env)
        port = subprocess.run([str(exe), str(p)], capture_output=True, text=True, env=env)
        check("host still parses %r" % src.strip()[:24], host.returncode, 0)
        check("port still parses %r" % src.strip()[:24], port.returncode, 0)

    print("%d/%d one-line statement gates" % (total - fails, total))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
