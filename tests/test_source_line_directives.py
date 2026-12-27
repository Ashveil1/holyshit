#!/usr/bin/env python3
"""emitted C names the source file and line it came from.

The gap this closes: the gcc build of a program turned every diagnostic into
a position in the generated C, which is a number nobody who wrote the .holy
file can act on. Each generated statement now carries a `#line` directive
naming the .holy file and the line the statement is on, so an assembler
error, a warning or a debugger breakpoint lands on the line the user wrote.

Four things are pinned: a directive exists for each statement line and names
the file; a program read from stdin has no file to name and gets none; a
broken asm block really does report the .holy path and line through the
compiler; and the C route still produces the same transcript as the
interpreter, so the directive changed no behaviour.
"""
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import hs  # noqa: E402

passed = failed = 0


def ok(name, detail=""):
    global passed
    passed += 1
    print(f"ok   {name} {detail}".rstrip())


def bad(name, detail=""):
    global failed
    failed += 1
    print(f"FAIL {name} {detail}".rstrip())


def case_directives_per_statement(work):
    src = "# one\nx = 1\nprint x\nprint x + 1\n"
    path = str(Path(work) / "stmts.holy")
    Path(path).write_text(src, encoding="utf-8")
    c = hs.gen_c(src, path)
    lines = c.split("\n")
    want = {f'#line 2 "{path}"', f'#line 3 "{path}"', f'#line 4 "{path}"'}
    got = {l for l in lines if l.startswith("#line")}
    missing = sorted(want - got)
    if missing:
        bad("directive per statement", f"missing={missing}")
        return
    if any("<main>" in l for l in got):
        bad("directive per statement", "named <main> for a real file")
        return
    ok("directive per statement", f"{len(got)} directives")


def case_stdin_has_no_file(work):
    src = "x = 1\nprint x\n"
    c = hs.gen_c(src)  # main_path defaults to "<main>"
    if any(l.startswith("#line") for l in c.split("\n")):
        bad("stdin gets no directive", "emitted one anyway")
        return
    ok("stdin gets no directive")


def case_asm_error_names_source(work):
    # On a host whose gcc drives an external assembler, the error names the
    # temporary .s file rather than the .holy path, because that assembler
    # never sees the #line directive. The directive itself is still pinned by
    # the first case; this leg needs an assembler that reads it, which the
    # x86-64 hosted toolchain does and the arm64 runner does not.
    if platform.machine() not in ("x86_64", "amd64"):
        print("skip asm error names the source: this host's assembler reports its "
              "own temporary .s, not the #line directive")
        return
    src = "# probe\nunsafe:\n  asm(\"not_a_real_instruction xyz\")\n"
    path = Path(work) / "broken.holy"
    path.write_text(src, encoding="utf-8")
    r = subprocess.run([sys.executable, str(ROOT / "hs.py"), "build", str(path),
                        "-o", str(Path(work) / "broken")],
                       capture_output=True, text=True,
                       cwd=str(ROOT))
    blob = r.stdout + r.stderr
    if r.returncode == 0:
        bad("asm error names the source", "build succeeded")
        return
    if f"{path}:3" not in blob:
        bad("asm error names the source", f"no {path}:3 in: {blob.strip()[:300]}")
        return
    ok("asm error names the source", f"{path}:3")


def case_same_transcript(work):
    src = "xs = [3, 1, 2]\nfor x in xs:\n  print x\n"
    path = Path(work) / "run.holy"
    path.write_text(src, encoding="utf-8")
    outs = {}
    for backend in ("interp", "native"):
        r = subprocess.run([sys.executable, str(ROOT / "hs.py"), "run", str(path),
                            "--backend", backend],
                           capture_output=True, text=True, cwd=str(ROOT))
        outs[backend] = (r.stdout.strip(), r.returncode)
    if outs["interp"] != outs["native"]:
        bad("native transcript unchanged", f"{outs}")
        return
    ok("native transcript unchanged", outs["native"][0].replace("\n", "/"))


def main():
    with tempfile.TemporaryDirectory() as work:
        case_directives_per_statement(work)
        case_stdin_has_no_file(work)
        case_asm_error_names_source(work)
        case_same_transcript(work)
    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
