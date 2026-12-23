#!/usr/bin/env python3
"""exit(code) on every hosted execution route: same code, same words, not catchable.

exit(code) is the one builtin that ends the process, so the program's own
output cannot show what it did - the route's return code is the result. The C
route had no runtime function for it at all: nothing defined `b_exit`, hs.py's
BUILTINS set did not carry the name, so a program that exited cleanly on the
interpreter, the IR, x64, the JIT and the self-hosted port died on the gcc
route with "unknown variable 'exit'". Inside a try block it was worse: that
unknown-variable error was *caught*, so the program carried on past the exit
and returned 0 - a program that means to stop reporting success.

Every case runs on every route and is compared on all three channels: return
code, stdout, stderr. Refusals are compared as text, so a route that refuses
for a different reason cannot pass by refusing something.

Routes: reference interp, reference-ir, ir-x64, JIT, the self-hosted port
(image built by the pinned seed) and gcc-native when the gc toolchain is
available. build_x64_ast is the same lowering as ir-x64 through another entry
point and is covered by test_x64.

Two routes refuse `exit()` with no arguments while building rather than at run
time, because a literal call's arity is known statically - the same way they
refuse `len()`. The x64 route exits 1 (the driver refused the program) and the
seed exits 70; the run-time routes exit 70. All of them use the interpreter's
own words, and the words are what this case checks; only the driver's status
differs, so those two are allowed their build-time status explicitly.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
env = dict(os.environ, HSROOT=str(ROOT),
           HSPATH=os.pathsep.join([str(ROOT), str(ROOT / 'selfhost'), str(ROOT / 'selfhost/be')]))

CASES = [
    # name, source, expected rc, expected stdout, expected stderr fragment
    ("code3",   'print "before"\nexit(3)\n',                         3,   "before\n", ""),
    ("code0",   'print "a"\nexit(0)\n',                              0,   "a\n", ""),
    ("code255", 'exit(255)\n',                                       255, "", ""),
    ("range",   'print "x"\nexit(300)\n',                            70,  "x\n",
     "exit code 300 outside 0..255 at line 2"),
    ("type",    'exit("nope")\n',                                    70,  "",
     "exit wants exit(code) with an Int in 0..255 at line 1"),
    ("noargs",  'exit()\n',                                          70,  "",
     "exit wants exit(code) with an Int in 0..255"),
    # not catchable: the interpreter raises HSExit, a BaseException, so no try
    # can hold it; the C route must leave through _exit, not through hs_err's
    # longjmp into a try frame.
    ("try",     'try:\n  exit(5)\nexcept as e:\n  print "caught"\n', 5,   "", ""),
    ("in_fn",   'def f():\n  exit(4)\nf()\n',                        4,   "", ""),
]

# route -> case -> rcs allowed (a build-time refusal instead of a run-time one)
ALLOWED_RC = {
    "x64": {"noargs": (1, 70)},
    "seed-native": {"noargs": (70, 1)},
}


JIT_BUILD_NOTICE = "hs: building the JIT driver"


def run(cmd, timeout=600):
    r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout)
    # The JIT route builds its driver once per machine and says so on stderr
    # before the program starts. That notice is the harness, not the program's
    # own output: on a cold cache the same case that passes warm would fail on
    # a stderr this test did not ask for.
    err = "".join(ln for ln in r.stderr.splitlines(True)
                  if not ln.startswith(JIT_BUILD_NOTICE))
    return r.returncode, r.stdout, err


def main():
    tmp = Path(tempfile.mkdtemp(prefix="hs-exit-"))
    have_gcc = bool(shutil.which("gcc") and
                    (os.path.exists("/usr/include/gc.h") or os.environ.get("CPATH")))
    seed = ROOT / "bootstrap" / "hs-hosted-x86_64"

    def seed_route(p):
        image = tmp / (p.stem + ".seed")
        rc, out, err = run([str(seed), str(p), str(image)])
        if rc == 0 and not image.exists():
            raise SystemExit("seed built nothing for %s: %r" % (p.name, err[-300:]))
        if rc != 0:
            return rc, out, err        # a build-time refusal is this route's answer
        return run([str(image)])

    routes = [
        ("interp", lambda p: run([sys.executable, str(ROOT / "interp.py"), str(p)])),
        ("ir", lambda p: run([sys.executable, str(ROOT / "ir.py"), str(p)])),
        ("x64", lambda p: run([sys.executable, str(ROOT / "hs.py"), "run", str(p),
                               "--backend", "x64"])),
        ("jit", lambda p: run([sys.executable, str(ROOT / "hs.py"), "run", str(p),
                               "--backend", "jit"])),
        ("seed-native", seed_route),
    ]
    if have_gcc:
        routes.append(("native", lambda p: run([sys.executable, str(ROOT / "hs.py"), "run",
                                                str(p), "--backend", "native"])))
    else:
        print("skip gcc-native: no gc toolchain (set CPATH to a directory with gc.h)", flush=True)

    fails = 0
    checks = 0
    for name, src, want_rc, want_out, want_err in CASES:
        p = tmp / (name + ".holy")
        p.write_text(src, encoding="utf-8")
        for label, go in routes:
            rc, out, err = go(p)
            allowed = ALLOWED_RC.get(label, {}).get(name, (want_rc,))
            checks += 1
            problems = []
            if rc not in allowed:
                problems.append("rc %r not in %r" % (rc, list(allowed)))
            if out != want_out:
                problems.append("stdout %r want %r" % (out, want_out))
            if want_err and want_err not in err:
                problems.append("stderr %r lacks %r" % (err.strip(), want_err))
            if not want_err and err.strip():
                problems.append("stderr %r want empty" % err.strip())
            if problems:
                fails += 1
                print("FAIL exit %-8s %-11s %s" % (name, label, "; ".join(problems)), flush=True)
            else:
                print("ok   exit %-8s %-11s rc=%s" % (name, label, rc), flush=True)

    print("%d/%d exit route cases" % (checks - fails, checks))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
