#!/usr/bin/env python3
"""an uncaught error names the calls that reached it, on every route.

The gap this closes: `error: cannot add Int and Str at line 3` says nothing
about which function line 3 belongs to once a program has more than one, and
nothing at all about an imported module. Every call now pushes a frame, and
the error printer walks them:

  error: cannot add Int and Str at line 3
    at a (t4.holy:3)
    at b (t4.holy:6)
    at c (t4.holy:9)
    at <main> (t4.holy:11)

What is pinned here: the trace itself on every hosted route (they must agree
byte for byte, which is the rule the rest of the suite holds them to), the
file name for a function in an imported module, that a caught error prints
nothing extra, and that a runaway recursion stays bounded instead of printing
a thousand identical lines.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKENDS = ("interp", "x64", "native")

passed = failed = 0


def ok(name, detail=""):
    global passed
    passed += 1
    print(f"ok   {name} {detail}".rstrip())


def bad(name, detail=""):
    global failed
    failed += 1
    print(f"FAIL {name} {detail}".rstrip())


def run(path, backend):
    r = subprocess.run([sys.executable, str(ROOT / "hs.py"), "run", str(path),
                        "--backend", backend],
                       capture_output=True, text=True, cwd=str(ROOT))
    return r.stdout, r.stderr, r.returncode


def check_routes(name, work, files, main, want_err, want_rc, want_out=""):
    """Run one program on every route and require the same answer from all."""
    global passed, failed
    main_path = Path(work) / main
    for fname, text in files.items():
        (Path(work) / fname).write_text(text, encoding="utf-8")
    seen = {}
    for backend in BACKENDS:
        seen[backend] = run(main_path, backend)
    base = seen["interp"]
    for backend, got in seen.items():
        if got[0] != base[0]:
            bad(name, f"{backend} stdout {got[0]!r} != interp {base[0]!r}")
            return
        if got[1] != base[1]:
            bad(name, f"{backend} stderr {got[1]!r} != interp {base[1]!r}")
            return
        if got[2] != base[2]:
            bad(name, f"{backend} rc {got[2]} != interp {base[2]}")
            return
    out, err, rc = base
    if rc != want_rc:
        bad(name, f"rc {rc} != {want_rc}: {err.strip()[:300]}")
        return
    if want_out and out.strip() != want_out:
        bad(name, f"stdout {out.strip()!r} != {want_out!r}")
        return
    if err.strip() != want_err.strip():
        bad(name, f"stderr {err.strip()!r} != {want_err.strip()!r}")
        return
    ok(name, f"{len(err.strip().splitlines())} stderr lines on {len(BACKENDS)} routes")


def case_chain(work):
    src = ('def a(x):\n'
           '  return x + "y"\n'
           '\n'
           'def b(x):\n'
           '  return a(x)\n'
           '\n'
           'def c(x):\n'
           '  return b(x)\n'
           '\n'
           'print c(1)\n')
    want = ('error: cannot add Int and Str at line 2\n'
            '  at a (chain.holy:2)\n'
            '  at b (chain.holy:5)\n'
            '  at c (chain.holy:8)\n'
            '  at <main> (chain.holy:10)\n')
    check_routes("chain of three calls", work, {"chain.holy": src}, "chain.holy",
                 want, 70)


def case_module_file(work):
    lib = 'def boom(a):\n  return a[5]\n'
    prog = ('import lib\n'
            '\n'
            'def go(v):\n'
            '  return lib.boom(v)\n'
            '\n'
            'print go([1, 2])\n')
    want = ('error: index out of range at line 2\n'
            '  at boom (lib.holy:2)\n'
            '  at go (prog.holy:4)\n'
            '  at <main> (prog.holy:6)\n')
    check_routes("a function in an imported module names its file", work,
                 {"lib.holy": lib, "prog.holy": prog}, "prog.holy", want, 70)


def case_caught_is_quiet(work):
    src = ('def bad():\n'
           '  try:\n'
           '    return [1][5]\n'
           '  except as e:\n'
           '    return "caught"\n'
           '\n'
           'print bad()\n')
    check_routes("a caught error prints no trace", work, {"caught.holy": src},
                 "caught.holy", "", 0, "caught")


def case_recursion_is_bounded(work):
    src = ('def down(n):\n'
           '  return down(n + 1)\n'
           '\n'
           'print down(0)\n')
    path = Path(work) / "rec.holy"
    path.write_text(src, encoding="utf-8")
    first = None
    for backend in BACKENDS:
        out, err, rc = run(path, backend)
        lines = err.strip().splitlines()
        if rc != 70 or not lines[0].startswith("error: stack overflow"):
            bad(f"recursion bounded ({backend})", f"rc={rc} err={err[:200]!r}")
            return
        if len(lines) > 24:
            bad(f"recursion bounded ({backend})", f"{len(lines)} lines")
            return
        if not any("more" in l for l in lines):
            bad(f"recursion bounded ({backend})", "no truncation marker")
            return
        if first is None:
            first = lines
        elif lines[0] != first[0]:
            bad(f"recursion bounded ({backend})", f"{lines[0]!r} != {first[0]!r}")
            return
    ok("recursion stays bounded", f"{len(first)} lines")


def main():
    with tempfile.TemporaryDirectory() as work:
        case_chain(work)
        case_module_file(work)
        case_caught_is_quiet(work)
        case_recursion_is_bounded(work)
    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
