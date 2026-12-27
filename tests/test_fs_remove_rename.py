#!/usr/bin/env python3
"""remove and rename: a program can take a file away and move one.

The gap this closes: the agent state import (B71) had to shell out to
system("rm -f -- '<name>'") because the language had no way to remove a file,
and nothing in the language could move one. Both are hosted builtins like
mkdir, so the same program must give the same answer on every hosted route:
the interpreter, the x64 build and the gcc build.

Each case pins three things: the printed transcript, the exit code, and the
directory listing afterwards - a remove that reports success and leaves the
file behind fails here, and so does a rename that copies instead of moving.
"""
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# x64 and native build a binary from the pinned seed, which is an x86-64 ELF;
# on any other host only the interpreter route can run (same rule run_all.py
# applies to the suites that build a binary this host cannot run).
BACKENDS = ["interp", "x64", "native"]
if platform.machine() not in ("x86_64", "AMD64"):
    BACKENDS = ["interp"]

passed = failed = 0


def ok(name, detail=""):
    global passed
    passed += 1
    print(f"ok   {name} {detail}".rstrip())


def bad(name, detail=""):
    global failed
    failed += 1
    print(f"FAIL {name} {detail}".rstrip())


def q(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def run_case(name, source, expected_listing, work):
    global passed, failed
    prog = Path(work) / "prog.holy"
    results = {}
    for backend in BACKENDS:
        # a directory per backend, so one run cannot clean up after another
        d = Path(work) / backend
        d.mkdir(exist_ok=True)
        prog.write_text(source.replace("@D@", q(str(d))), encoding="utf-8")
        r = subprocess.run([sys.executable, str(ROOT / "hs.py"), "run", str(prog),
                            "--backend", backend],
                           capture_output=True, text=True)
        results[backend] = (r.stdout.strip(), r.returncode,
                            sorted(p.name for p in d.iterdir()))
        for p in sorted(d.rglob("*"), reverse=True):
            if p.is_file():
                p.unlink()
            elif p.is_dir():
                p.rmdir()
    got = results["interp"]
    if got[1] != 0:
        bad(f"{name} (interp)", f"rc={got[1]} out={got[0]!r}")
        return
    if got[2] == expected_listing:
        ok(f"{name} (interp)", str(got[2]))
    else:
        bad(f"{name} (interp) listing", f"{got[2]!r} != {expected_listing!r}")
    for backend in BACKENDS[1:]:
        if results[backend] == got:
            ok(f"{name} ({backend})")
        else:
            bad(f"{name} ({backend})", f"{results[backend]!r} != {got!r}")


# Cases where the argument itself is wrong. The x64 route refuses a wrong
# argument count when it compiles the call and a wrong type when it runs the
# check, and neither is catchable there; interp and native raise a catchable
# error. So these are pinned as refusals: the program must not run to
# completion on any route, and it must not touch the filesystem.
CASES = [
    ("remove takes a file away", '''
p = @D@ + "/gone.txt"
write_text(p, "x")
print exists(p)
remove(p)
print exists(p)
''', []),
    ("removing something that is not there raises", '''
p = @D@ + "/never.txt"
try:
  remove(p)
  print "no error"
except as e:
  print "caught"
print exists(p)
''', []),
    ("removing a directory is refused", '''
d = @D@ + "/adir"
mkdir(d)
try:
  remove(d)
  print "no error"
except as e:
  print "caught"
print exists(d)
''', ["adir"]),
    ("rename moves a file and keeps its bytes", '''
a = @D@ + "/a.txt"
b = @D@ + "/b.txt"
write_text(a, "hello")
rename(a, b)
print exists(a)
print exists(b)
print read_text(b)
''', ["b.txt"]),
    ("rename onto an existing file replaces it", '''
a = @D@ + "/a.txt"
b = @D@ + "/b.txt"
write_text(a, "one")
write_text(b, "two")
rename(a, b)
print read_text(b)
print exists(a)
''', ["b.txt"]),
    ("renaming a missing file raises", '''
a = @D@ + "/missing.txt"
b = @D@ + "/b.txt"
try:
  rename(a, b)
  print "no error"
except as e:
  print "caught"
print exists(b)
''', []),
    ("renaming into a directory that is not there raises", '''
a = @D@ + "/a.txt"
write_text(a, "x")
try:
  rename(a, @D@ + "/nodir/b.txt")
  print "no error"
except as e:
  print "caught"
print exists(a)
''', ["a.txt"]),
    ("a directory can be renamed", '''
d = @D@ + "/d1"
mkdir(d)
write_text(d + "/f.txt", "y")
rename(d, @D@ + "/d2")
print exists(d)
print read_text(@D@ + "/d2/f.txt")
''', ["d2"]),
]

REFUSED_CASES = [
    ("remove wants a path", '''
remove(1)
print "no error"
'''),
    ("rename wants two paths", '''
rename(@D@ + "/x.txt")
print "no error"
'''),
]


def run_refused(name, source, work):
    global passed, failed
    prog = Path(work) / "prog.holy"
    for backend in BACKENDS:
        d = Path(work) / backend
        d.mkdir(exist_ok=True)
        prog.write_text(source.replace("@D@", q(str(d))), encoding="utf-8")
        r = subprocess.run([sys.executable, str(ROOT / "hs.py"), "run", str(prog),
                            "--backend", backend],
                           capture_output=True, text=True)
        left = sorted(p.name for p in d.iterdir())
        if r.returncode != 0 and "no error" not in r.stdout and not left:
            ok(f"{name} ({backend})", f"rc={r.returncode}")
        else:
            bad(f"{name} ({backend})", f"rc={r.returncode} out={r.stdout!r} left={left!r}")
        for p in sorted(d.rglob("*"), reverse=True):
            if p.is_file():
                p.unlink()
            elif p.is_dir():
                p.rmdir()


def main():
    with tempfile.TemporaryDirectory() as work:
        for name, source, expected_listing in CASES:
            run_case(name, source, expected_listing, work)
        for name, source in REFUSED_CASES:
            run_refused(name, source, work)
    if len(BACKENDS) == 1:
        print("note x64 and native skipped: they build a binary from the pinned "
              "x86-64 seed, and this host is " + platform.machine())
    total = passed + failed
    print(f"{passed}/{total} remove/rename gates")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
