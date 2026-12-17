#!/usr/bin/env python3
"""`hs run` auto chain: a broken gcc must not stop the program.

The auto backend walks JIT -> x64 -> gcc -> (reference interpreter). A gcc
that exists but cannot build (missing libgc headers, a broken toolchain)
used to be a dead end: the build error surfaced and the program never ran,
even though the interpreter could run it. A fake gcc that always fails
stands in for that environment here. Explicit `--backend native` and
`hs build` stay strict: they asked for the native artifact itself.
"""
from pathlib import Path
import os, stat, subprocess, sys, tempfile
ROOT = Path(__file__).resolve().parent.parent

passed = failed = 0
def check(ok, label, detail=''):
    global passed, failed
    passed += int(ok); failed += int(not ok)
    print(('ok  ' if ok else 'FAIL'), label, ('' if ok else detail), flush=True)

with tempfile.TemporaryDirectory(prefix='hs auto fallback ') as temp:
    d = Path(temp)
    fakegcc = d / 'gcc'
    fakegcc.write_text('#!/bin/sh\nexit 1\n')
    fakegcc.chmod(fakegcc.stat().st_mode | stat.S_IXUSR)
    env = dict(os.environ, PATH=str(d) + os.pathsep + os.environ.get('PATH', ''),
               PYTHONDONTWRITEBYTECODE='1')
    big = d / 'big.holy'
    big.write_text('n = int(argv()[0])\nr = 1\nfor i in range(2, n + 1):\n'
                   '  r = r * i\nprint r\n')
    # outside the x64 subset, so the auto chain must reach the interpreter even
    # when gcc cannot build. ticks used to be the vehicle until the x64 backend
    # gained a userland runtime for it (B46-era ticks work), which quietly
    # turned this into a test of the x64 route: it passed without ever reaching
    # the arm it exists for. readkey() is still refused, and the refusal is
    # asserted below so the day it lands here this fails instead of going quiet.
    sub = d / 'sub.holy'
    sub.write_text('if false:\n  print readkey()\nprint "ok"\n')

    def run(args):
        return subprocess.run([sys.executable, str(ROOT / 'hs.py')] + args,
                              capture_output=True, text=True, timeout=120, env=env)

    r = run(['xbuild', str(sub), '-o', str(d / 'sub.x')])
    check(r.returncode != 0 and 'readkey' in r.stderr and 'not a value' in r.stderr,
          'the fallback probe is still outside the x64 subset',
          repr((r.returncode, r.stderr[-200:])))

    r = run(['run', str(sub)])
    check((r.returncode, r.stdout) == (0, 'ok\n'),
          'auto falls back to the interpreter when gcc cannot build',
          repr((r.returncode, r.stdout, r.stderr[-200:])))
    check('compile failed' not in r.stderr,
          'the failing native route stays silent after fallback',
          repr(r.stderr[-200:]))

    # unified 62-bit Int (owner decision): no backend rescues the overflow;
    # the trap surfaces as-is on the auto chain
    r = run(['run', str(big), '20'])
    check(r.returncode == 97 and 'Int outside the 62-bit range' in r.stderr
          and '2432902008176640000' not in r.stdout,
          'auto surfaces the unified 62-bit trap on every backend',
          repr((r.returncode, r.stdout, r.stderr[-200:])))

    err = d / 'err.holy'
    err.write_text('print 1 / 0\n')
    r = run(['run', str(err)])
    check(r.returncode == 70 and 'division by zero' in r.stderr,
          'a program error still surfaces truthfully after fallback',
          repr((r.returncode, r.stderr[-200:])))

    r = run(['run', str(big), '--backend', 'native', '20'])
    check(r.returncode != 0 and '2432902008176640000' not in r.stdout,
          'explicit native backend does not fall back',
          repr((r.returncode, r.stdout, r.stderr[-200:])))

    out = d / 'big-bin'
    r = run(['build', str(big), '-o', str(out)])
    check(r.returncode != 0 and not out.exists(),
          'hs build stays strict under a broken gcc',
          repr((r.returncode, r.stderr[-200:])))

print(passed, 'passed,', failed, 'failed')
sys.exit(1 if failed else 0)
