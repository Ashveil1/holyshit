#!/usr/bin/env python3
"""A real program, built and run the way a user builds one (B66).

Every other suite here tests a kernel or a library. None of them compiles a
program somebody would actually run, and none of them reads the C the compiler
emits. That is how #599 stayed invisible for as long as it did: the emitter
returned early for a function with no `ensures`, so an uncontracted function's
returns were never emitted, and every suite passed because the functions they
exercise carry contracts.

This gate compiles agent/repl.holy - 492 lines over seventeen agent modules, the
program a person actually talks to - through the native route: emit the C, gcc
it with the runtime, run it, and assert what it prints. Then it checks the C for
the shape #599 broke, in three independent ways: every emitted function ends in
a return, gcc is asked to refuse a function that can fall off its end, and the
checker itself is shown to fail on a body that does.

No golden C. A checked-in expectation reds on every legitimate codegen change,
so the assertions are on structure and on behaviour, never on the text.
"""
import importlib.util
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPL = ROOT / "agent" / "repl.holy"
TERMINATORS = ("return", "__builtin_unreachable", "abort(", "hs_panic")


def load_hs():
    spec = importlib.util.spec_from_file_location("hs_under_test", ROOT / "hs.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


hs = load_hs()


def emit(path, src=None):
    """The C the compiler emits for a program, without writing it anywhere."""
    src = path.read_text() if src is None else src
    gen = hs.Gen(hs.interp.parse_program(src, path=str(path)), str(path))
    return gen.build()


def functions(c):
    """(name, last statement, line) for every function the emitter produced."""
    lines = c.splitlines()
    out = []
    for i, line in enumerate(lines):
        m = re.match(r"^static Val (hsF_\d+)\(", line)
        if not m:
            continue
        depth, started, body = 0, False, []
        for j in range(i, len(lines)):
            ln = lines[j]
            if not started:
                if "{" in ln:
                    started = True
                    depth = ln.count("{") - ln.count("}")
                    body.append(ln.split("{", 1)[1])
                continue
            depth += ln.count("{") - ln.count("}")
            body.append(ln)
            if depth == 0:
                break
        text = "\n".join(body).rsplit("}", 1)[0]
        tail = [l.strip() for l in text.splitlines() if l.strip()]
        out.append((m.group(1), tail[-1] if tail else "", i + 1))
    return out


def falling_off(c):
    """Functions whose last statement is not a terminator."""
    return [(n, last, line) for n, last, line in functions(c)
            if not last.startswith(TERMINATORS)]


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


# 1. the shape #599 broke, on the smallest program that shows it: one function
# with a contract and one without, both returning. An uncontracted function is
# the case the emitter used to skip.
TINY = """def plain():
  return 7

def contracted(n) ensures result > 0:
  return n + 1

print plain()
print contracted(1)
"""
tiny = emit(ROOT / "tiny.holy", TINY)
tiny_funcs = functions(tiny)
check("the tiny program emits both functions", len(tiny_funcs), 2)
check("no emitted function falls off its end", falling_off(tiny), [])

# 2. the checker can fail, so case 1 and case 3 cannot pass by finding nothing
PLANTED = """
static Val hsF_0(Val *hsA, int hsN, int hsCallLine) {
  (void)hsN; (void)hsCallLine;
  Val x = v_int(1LL);
}
"""
check("the checker flags a body with no return",
      [n for n, _l, _ln in falling_off(PLANTED)], ["hsF_0"])

# 3. the real program: 492 lines, seventeen modules, the program a person runs
repl_c = emit(REPL)
repl_funcs = functions(repl_c)
check("the real program emitted a function per def (floor, not a pin)",
      len(repl_funcs) >= 100, True)
check("no function in the real program falls off its end", falling_off(repl_c), [])

# 4. gcc is asked the same question independently: a function that can reach
# its closing brace without returning is an error, not a warning
with tempfile.TemporaryDirectory(prefix="realprog-") as d:
    d = Path(d)
    c_path = d / "repl.holy.c"
    c_path.write_text(repl_c)
    exe = d / "repl"
    rt_o = d / "rt.o"
    gen_o = d / "gen.o"
    # the runtime is held to the same rule as the generated C: a function that
    # can reach its closing brace without returning is an error here too. What
    # makes that pass is hs_err being declared noreturn - sixteen functions in
    # rt.c end in a call to it, and without the declaration the compiler cannot
    # see that the call never returns.
    cc_rt = subprocess.run(["gcc", "-O2", "-Werror=return-type", "-c", "-I",
                            hs.RT_DIR, os.path.join(hs.RT_DIR, "rt.c"),
                            "-o", str(rt_o)],
                           capture_output=True, text=True, timeout=300)
    # exit code, not empty stderr: this case is about falling off the end, and
    # any other diagnostic gcc has about rt.c is a separate question.
    check("the runtime compiles with -Werror=return-type", cc_rt.returncode, 0)
    cc = subprocess.run(["gcc", "-O2", "-Werror=return-type", "-I", hs.RT_DIR,
                         "-c", str(c_path), "-o", str(gen_o)],
                        capture_output=True, text=True, timeout=300)
    check("gcc refuses a fall-off-end function in the emitted C",
          (cc.returncode, cc.stderr[-400:] if cc.returncode else ""), (0, ""))
    # and nothing gcc says is about the file this gate generated: -Werror only
    # promotes the one diagnostic this case is about, so a different warning
    # against the emitted C would leave the exit code at 0 and still mean the
    # generated file is wrong.
    check("no diagnostic mentions the generated file",
          [l for l in cc.stderr.splitlines() if "repl.holy.c" in l], [])
    link = subprocess.run(["gcc", str(gen_o), str(rt_o), "-lgc", "-lm", "-ldl",
                           "-rdynamic", "-o", str(exe)],
                          capture_output=True, text=True, timeout=300)
    check("the program links", (link.returncode, link.stderr[-300:]), (0, ""))

    # 5. and the program runs: a real session, in a scratch directory with its
    # state directory inside it, so the run cannot touch the tree it was built
    # from (B69: the state no longer goes next to the program or the cwd)
    def session():
        run_dir = Path(tempfile.mkdtemp(prefix="realprog-run-", dir=str(d)))
        r = subprocess.run([str(exe)], input="remember the sky is blue\n"
                                             "what is the sky\nquit\n",
                           capture_output=True, text=True, cwd=str(run_dir),
                           env=dict(os.environ,
                                    HS_AGENT_STATE_DIR=str(run_dir / "state")),
                           timeout=120)
        return r.returncode, r.stdout.splitlines(), r.stderr[-300:]

    rc, out, err = session()
    check("the real program exits 0", (rc, err), (0, ""))
    check("it says who it is", out[0].startswith("holyshit agent v"), True)
    check("it files what it is told",
          [l for l in out if l.startswith("remembered the sky is blue")],
          ["remembered the sky is blue (filed as a kind-of)"])
    check("it answers from what it stored",
          [l for l in out if l.startswith("i know the sky")], ["i know the sky is blue"])
    check("it says goodbye", out[-1], "bye")

    # 6. a second run in a fresh directory says the same thing, so nothing in
    # the first run's state was load-bearing for the output above
    rc2, out2, _err2 = session()
    check("a second run agrees", (rc2, out2), (rc, out))

print("%d/%d real-program gates" % (total - fails, total))
sys.exit(1 if fails else 0)
