#!/usr/bin/env python3
"""The netguard harness reports a timeout as a timeout.

run_hs() in tests/test_netguard.py is the only way that suite invokes a
program, and every caller unpacks three values. Its timeout and failed-build
paths returned two, so a slow route surfaced as "ValueError: not enough values
to unpack (expected 3, got 2)" and the reason was lost: on 51840171736 and
51881367607 the interp guard leg hit its 40s budget and the suite died before
it could say which host or that it was a timeout at all.

This gate pins every return path of run_hs() to the same three-value shape and
pins the timeout path's code and wording, so a timeout is reported by the leg
that hit it instead of raised out of the harness.
"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_netguard as ng

passed = failed = 0


def ok(name, detail=""):
    global passed
    passed += 1
    print(f"ok   {name} {detail}".rstrip())


def bad(name, detail=""):
    global failed
    failed += 1
    print(f"FAIL {name} {detail}".rstrip())


def shape(result, label):
    """Every caller unpacks three values; a two-value return is the bug."""
    if isinstance(result, tuple) and len(result) == 3:
        ok(label, f"rc={result[0]}")
        return True
    n = len(result) if isinstance(result, tuple) else "not a tuple"
    bad(label, f"got {n} values: {result!r}")
    return False


def main():
    real_run = subprocess.run

    def run_that_times_out(cmd, *a, **kw):
        # only the bounded program invocation times out; a build call has no
        # timeout and must still reach the real runner
        if kw.get("timeout") is not None:
            raise subprocess.TimeoutExpired(cmd, kw["timeout"])
        return real_run(cmd, *a, **kw)

    subprocess.run = run_that_times_out
    try:
        timed = ng.run_hs("interp", ng.HTTP_SRC, ["http://127.0.0.1/"], {}, 40)
    finally:
        subprocess.run = real_run

    if shape(timed, "a timeout returns three values"):
        rc, out, dt = timed
        if rc == -3 and "hung past 40s" in out:
            ok("a timeout is rc -3 and says how long it waited", out)
        else:
            bad("a timeout is rc -3 and says how long it waited", f"rc={rc} out={out!r}")
        if isinstance(dt, float) and dt >= 0:
            ok("a timeout reports elapsed seconds", f"{dt:.3f}s")
        else:
            bad("a timeout reports elapsed seconds", repr(dt))

    broken = ng.run_hs("x64", "def (\n", [], {}, 40)
    if shape(broken, "a failed build returns three values"):
        rc, out, dt = broken
        if rc == -2 and out:
            ok("a failed build is rc -2 and carries the reason", out.splitlines()[-1][:100])
        else:
            bad("a failed build is rc -2 and carries the reason", f"rc={rc} out={out!r}")

    total = passed + failed
    print(f"{passed}/{total} netguard harness shape gates")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
