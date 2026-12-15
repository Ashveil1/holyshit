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

Both routes go through `hs.py run --backend`, the same way every other suite
drives a backend. A control program (print(42)) runs first: if it does not
print, the host cannot capture this backend's output at all and the failure
says so instead of blaming ticks.

Both programs call main() at the end, the shape bench/a19_dict_benchmark.holy
and the rest of the tree use, so ticks() is exercised inside a function body
and not only at top level. A program written as `def main(): print(42)` with
no call only defines main - the language does not call it - so it prints
nothing on every route, including the interpreter, and the control then
blames the host for a wrong probe. That is how this suite failed first.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

CONTROL = """def main():
  print(42)

main()
"""

PROG = """def main():
  a = ticks()
  n = 0
  while ticks() - a < 5:
    n = n + 1
  b = ticks()
  print(a)
  print(b)
  print(n > 0)

main()
"""

# Ten years of uptime in milliseconds. Not a value to compare against, just a
# ceiling that a milliseconds clock cannot exceed on any machine running this.
CEILING = 10 * 365 * 24 * 3600 * 1000


def run(prog, backend):
    return subprocess.run(
        [sys.executable, str(ROOT / "hs.py"), "run", str(prog),
         "--backend", backend],
        capture_output=True, text=True, timeout=300)


def shape(text, who, extra=""):
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    assert len(lines) >= 3, (who, "expected three lines, got", repr(text),
                             extra)
    a, b = int(lines[0]), int(lines[1])
    assert 0 < a, (who, "ticks() is not positive", a)
    assert a < CEILING, (who, "ticks() is not a plausible uptime in ms", a)
    assert b >= a + 5, (who, "the clock did not advance 5 ms across the wait",
                        a, b)
    assert lines[2] == "true", (who, "the wait loop never ran", text)
    return a, b


def main():
    with tempfile.TemporaryDirectory(prefix="ticks-") as t:
        d = Path(t)

        control = d / "control.holy"
        control.write_text(CONTROL)
        c = run(control, "x64")
        assert c.returncode == 0, ("control x64", c.returncode, c.stdout,
                                   c.stderr)
        assert c.stdout.strip() == "42", (
            "the control program did not print on the x64 backend, so this "
            "host cannot capture its output and the ticks result below would "
            "not mean anything", repr(c.stdout), repr(c.stderr))

        prog = d / "timed.holy"
        prog.write_text(PROG)
        x = run(prog, "x64")
        assert x.returncode == 0, ("x64 ticks", x.returncode, x.stdout,
                                   x.stderr)
        a, b = shape(x.stdout, "x64", x.stderr)

        i = run(prog, "interp")
        assert i.returncode == 0, ("interp ticks", i.returncode, i.stdout,
                                   i.stderr)
        ia, ib = shape(i.stdout, "interp", i.stderr)
    print(f"ok ticks: x64 {a}..{b} ms, interp {ia}..{ib} ms, both positive, "
          f"monotonic across a 5 ms wait, inside a plausible uptime")
    print("1/1 ticks() reports monotonic milliseconds on x64 and interp")


if __name__ == "__main__":
    main()
