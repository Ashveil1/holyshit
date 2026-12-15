#!/usr/bin/env python3
"""ticks() in the x64 backend: monotonic milliseconds, shaped like interp.

The x64 backend had no userland ticks runtime, so a program that timed itself
could not be built for it at all: the refusal named a freestanding-only
builtin. It now asks the kernel for CLOCK_MONOTONIC through a raw syscall and
reports milliseconds, the same unit and shape as the interpreter's b_ticks.

This asserts shape, not equality: the two backends never agree on a value.
Both runs have to satisfy the same three things:

  - the first call is a positive Int below a plausible uptime ceiling
  - the second call is at least 5 ms later, which the program waits for
  - the wait loop actually ran, so a clock stuck at a constant cannot pass

The x64 half needs the x64 backend only, which builds without gcc.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PROG = """
def main():
  a = ticks()
  n = 0
  while ticks() - a < 5:
    n = n + 1
  b = ticks()
  print(a)
  print(b)
  print(n > 0)
"""

# Ten years of uptime in milliseconds. Not a value to compare against, just a
# ceiling that a milliseconds clock cannot exceed on any machine running this.
CEILING = 10 * 365 * 24 * 3600 * 1000


def shape(text, who):
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    assert len(lines) >= 3, (who, "expected three lines", text)
    a, b = int(lines[0]), int(lines[1])
    assert 0 < a, (who, "ticks() is not positive", a)
    assert a < CEILING, (who, "ticks() is not a plausible uptime in ms", a)
    assert b >= a + 5, (who, "the clock did not advance 5 ms across the wait",
                        a, b)
    assert lines[2] == "True", (who, "the wait loop never ran", text)
    return a, b


def main():
    with tempfile.TemporaryDirectory(prefix="ticks-") as t:
        d = Path(t)
        prog = d / "t.holy"
        prog.write_text(PROG)
        exe = d / "t"
        build = subprocess.run(
            [sys.executable, str(ROOT / "hs.py"), "xbuild", str(prog),
             "-o", str(exe)],
            capture_output=True, text=True)
        assert build.returncode == 0, build.stdout + build.stderr
        got = subprocess.run([str(exe)], capture_output=True, text=True,
                             timeout=120)
        assert got.returncode == 0, got.stdout + got.stderr
        a, b = shape(got.stdout, "x64")
        ref = subprocess.run(
            [sys.executable, str(ROOT / "interp.py"), str(prog)],
            capture_output=True, text=True, timeout=120)
        assert ref.returncode == 0, ref.stdout + ref.stderr
        ia, ib = shape(ref.stdout, "interp")
    print(f"ok ticks: x64 {a}..{b} ms, interp {ia}..{ib} ms, both positive, "
          f"monotonic across a 5 ms wait, inside a plausible uptime")
    print("1/1 ticks() reports monotonic milliseconds on x64 and interp")


if __name__ == "__main__":
    main()
