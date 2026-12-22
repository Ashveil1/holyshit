#!/usr/bin/env python3
"""The real programs in this tree, built and run (B68).

B66 proved one program end to end. One program is not the language, so this
takes the programs that are already here - the tour in examples/, the corpus
driver, three evals/ref programs that print a defined result with no arguments -
and holds each of them to two things:

  the C the compiler emits for it compiles under -Werror=return-type, and every
  function it emits ends in a terminator rather than falling off its end

  the native build and the interpreter agree on what the program prints and on
  its exit code

The second is a differential oracle, not a stored expectation: a legitimate
codegen change cannot red it, and a divergence between the two routes cannot
pass it. There is no golden C and no golden output anywhere in this file.

What it does not prove: that either route is right. A program both routes get
wrong the same way passes here, which is why B66 keeps its one hand-checked
behaviour next to this.

Exclusions are by name with the reason, and the exclusion is tested rather than
asserted - see the first cases.
"""
import importlib.util
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD_TIMEOUT = 90
RUN_TIMEOUT = 20
TERMINATORS = ("return", "__builtin_unreachable", "abort(", "hs_panic")

CORPUS = [
    "examples/01_basics.holy", "examples/02_strings.holy",
    "examples/03_collections.holy", "examples/04_functions.holy",
    "examples/05_errors.holy", "examples/06_modules.holy",
    "examples/07_extern.holy", "examples/08_unsafe.holy",
    "examples/09_sorting.holy", "examples/10_json.holy",
    "examples/closure.holy", "examples/ffi.holy", "examples/fib.holy",
    "examples/gfx_surface.holy", "examples/hello.holy", "examples/primes.holy",
    "examples/reverse.holy", "examples/times_table.holy",
    "agent/corpusdrv.holy",
    "evals/ref/count_evens.holy", "evals/ref/first_dup.holy",
    "evals/ref/sum_args.holy",
]

# Not compared against the interpreter, with the reason. The case below runs
# each of these twice natively and asserts the two runs really do disagree, so
# this list cannot quietly become a place to hide a divergence.
UNSTABLE_NATIVELY = {
    "examples/08_unsafe.holy":
        "prints as_int(as_ptr(p)), a raw heap address: it changes on every "
        "native run, so the differential oracle cannot apply to it. Its C is "
        "still checked, and the interpreter is still checked for determinism.",
}

# Left out of the corpus entirely, with the reason, so the list stays honest as
# the tree grows.
LEFT_OUT = {
    "ai/wnn/": "every program there reads a data file that is not in the tree",
    "bench/": "benchmarks: bench/dict runs past a minute natively",
    "agent/repl.holy": "B66 owns it, with a typed session and a real assertion",
    "agent/ (modules)": "libraries, not programs: they exit 0 and print nothing",
    "kernel/, selfhost/, std/, tests/": "not programs: freestanding images, the "
        "compiler's own sources, libraries, and the suites themselves",
}


def load_hs():
    spec = importlib.util.spec_from_file_location("hs_under_test", ROOT / "hs.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


hs = load_hs()


def run(cmd, timeout, what):
    """subprocess.run, with a timeout that names the program it gave up on."""
    try:
        return subprocess.run(cmd, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise AssertionError("%s timed out after %ss: %s"
                             % (what, timeout, " ".join(str(c) for c in cmd)))


def interp(path):
    r = run([sys.executable, str(ROOT / "interp.py"), str(ROOT / path)],
            RUN_TIMEOUT, "interpreter run")
    return r.returncode, r.stdout


def emit(path):
    src = (ROOT / path).read_text()
    gen = hs.Gen(hs.interp.parse_program(src, path=str(ROOT / path)),
                 str(ROOT / path))
    return gen.build()


def functions(c):
    """(name, last statement) for every function the emitter produced."""
    lines = c.splitlines()
    out = []
    for i, line in enumerate(lines):
        if not line.startswith("static Val hsF_"):
            continue
        name = line.split("(")[0].split()[-1]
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
        out.append((name, tail[-1] if tail else ""))
    return out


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


# 1. the corpus and the exclusions are honest before anything is run
check("every corpus program exists",
      [p for p in CORPUS if not (ROOT / p).is_file()], [])
check("every exclusion names a corpus program",
      [p for p in UNSTABLE_NATIVELY if p not in CORPUS], [])
# an exclusion skips the differential only: the program stays in the corpus, so
# its C is still emitted, compiled and checked. Dropping it from CORPUS instead
# would be the quiet way to make this gate green.
check("an excluded program is still in the corpus",
      [p for p in UNSTABLE_NATIVELY if p not in CORPUS], [])
check("every exclusion has a reason",
      [p for p, why in UNSTABLE_NATIVELY.items() if not why.strip()], [])

# 2. the interpreter is deterministic on every corpus program, which is what
# makes it usable as the reference side of the differential
unstable = [p for p in CORPUS if interp(p) != interp(p)]
check("the interpreter agrees with itself on every program", unstable, [])

# 3. each excluded program is excluded for the reason given: run it twice
# natively and require the two runs to differ
with tempfile.TemporaryDirectory(prefix="realcorpus-") as tmp:
    tmp = Path(tmp)
    stable_after_all = []
    for path, why in UNSTABLE_NATIVELY.items():
        exe = tmp / (Path(path).stem + ".bin")
        b = run([sys.executable, str(ROOT / "hs.py"), "build", str(ROOT / path),
                 "-o", str(exe)], BUILD_TIMEOUT, "native build")
        if b.returncode:
            check("excluded program %s still builds" % path, b.stderr[-200:], "")
            continue
        a1 = run([str(exe)], RUN_TIMEOUT, "native run")
        a2 = run([str(exe)], RUN_TIMEOUT, "native run")
        if (a1.returncode, a1.stdout) == (a2.returncode, a2.stdout):
            stable_after_all.append(path)
    check("every excluded program really is unstable natively",
          stable_after_all, [])

    # 4. tier 1 over the whole corpus: the emitted C compiles under the
    # return-type rule, and no emitted function falls off its end
    rt_h = str(Path(hs.RT_DIR) / "rt.h")
    struct_failures = []
    checked_functions = 0
    for path in CORPUS:
        c = emit(path)
        c_path = tmp / (Path(path).stem + ".c")
        c_path.write_text(c)
        cc = run(["gcc", "-O2", "-Werror=return-type", "-I", hs.RT_DIR,
                  "-I", str(Path(rt_h).parent), "-c", str(c_path),
                  "-o", str(tmp / (Path(path).stem + ".o"))],
                 BUILD_TIMEOUT, "gcc on the emitted C")
        if cc.returncode:
            struct_failures.append((path, cc.stderr.strip().splitlines()[-1][:90]))
            continue
        funcs = functions(c)
        checked_functions += len(funcs)
        bad = [(n, last) for n, last in funcs
               if not last.startswith(TERMINATORS)]
        if bad:
            struct_failures.append((path, bad[:3]))
    check("every corpus program's C compiles and keeps its returns",
          struct_failures, [])
    check("the structure cases actually looked at functions",
          checked_functions > 100, True)

    # 5. tier 2: the native build and the interpreter agree, program by program
    disagreements = []
    compared = 0
    for path in CORPUS:
        if path in UNSTABLE_NATIVELY:
            continue
        exe = tmp / (Path(path).stem + ".bin")
        b = run([sys.executable, str(ROOT / "hs.py"), "build", str(ROOT / path),
                 "-o", str(exe)], BUILD_TIMEOUT, "native build")
        if b.returncode:
            disagreements.append((path, "build failed", b.stderr[-200:]))
            continue
        n = run([str(exe)], RUN_TIMEOUT, "native run")
        want = interp(path)
        compared += 1
        if (n.returncode, n.stdout) != want:
            disagreements.append((path, (n.returncode, n.stdout[:200]),
                                  (want[0], want[1][:200])))
    check("every program the oracle applies to agrees with the interpreter",
          disagreements, [])
    check("the oracle actually compared programs", compared >= 20, True)

print("%d/%d real-corpus gates" % (total - fails, total))
sys.exit(1 if fails else 0)
