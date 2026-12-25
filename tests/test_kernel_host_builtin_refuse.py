#!/usr/bin/env python3
"""A kernel image refuses the host builtins by name, on every backend.

A freestanding image has no host: no argv, no stdin, no filesystem, no shell.
The x64 backend has always said so ("builtin 'open' not in x64 subset"), but
the IR route did not - it built the call, emitted a reference to the hosted
"bi_call" stub, and died inside the linker with

    ValueError: undefined label bi_call

which is a compiler crash, not a refusal. The self-hosted IR compiler did the
same and printed the raw tagged error with its own line number. This suite
pins the refusal on all three routes, in the same words, with the program's
line - and pins that a hosted program still opens files, so the gate cannot be
satisfied by refusing everywhere.
"""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from x64gen import build_x64, build_xkernel  # noqa: E402

ENV = dict(os.environ,
           HSPATH=str(ROOT) + ':' + str(ROOT / 'kernel') + ':' +
                  str(ROOT / 'selfhost') + ':' + str(ROOT / 'selfhost/be'),
           HSROOT=str(ROOT))
os.environ['HSPATH'] = ENV['HSPATH']

# One call each, as a kernel would write it. open/read/write/close take a
# handle; input/env/system/argv are the rest of the hosted group.
CASES = [
    ('open', 'f = open("/x", "r")'),
    ('read', 'f = read(0)'),
    ('write', 'write(1, "x")'),
    ('close', 'close(0)'),
    ('input', 'x = input()'),
    ('env', 'x = env("HOME")'),
    ('system', 'system("true")'),
    ('argv', 'x = argv()'),
]

BASE = 'print "k"\n'
checks = failed = 0


def check(label, ok, detail=''):
    global checks, failed
    checks += 1
    if ok:
        print('ok   %s' % label)
    else:
        failed += 1
        print('FAIL %s %s' % (label, detail))


def build(fn, src, out, **kw):
    """Run a builder, returning (rc, stdout+stderr) instead of raising."""
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            rc = fn(str(src), str(out), **kw)
    except Exception as e:  # noqa: BLE001 - the crash is the bug
        return 1, '%s: %s' % (type(e).__name__, e)
    return rc, buf.getvalue()


def main():
    with tempfile.TemporaryDirectory(prefix='krefuse-') as td:
        d = Path(td)

        # 1. the IR route refuses each host builtin by name, at the program's
        #    line, and never reaches the linker.
        for name, call in CASES:
            src = d / ('k_%s.holy' % name)
            src.write_text(BASE + call + '\n')
            rc, out = build(build_xkernel, src, d / 'out', ir_backend=True)
            want = "builtin '%s' not in x64 subset at line 2" % name
            check('ir refuses %s' % name,
                  rc != 0 and want in out and 'undefined label' not in out
                  and 'ValueError' not in out, out.strip()[-200:])

        # 2. the AST route says the same words - the two must not drift apart.
        for name, call in CASES[:2]:
            src = d / ('a_%s.holy' % name)
            src.write_text(BASE + call + '\n')
            rc, out = build(build_xkernel, src, d / 'out', ir_backend=False)
            want = "builtin '%s' not in x64 subset at line 2" % name
            check('ast refuses %s' % name, rc != 0 and want in out,
                  out.strip()[-200:])

        # 3. the self-hosted IR compiler refuses in the same words, with the
        #    program's line, instead of printing the raw tagged error.
        src = d / 'k_selfhost.holy'
        src.write_text(BASE + CASES[0][1] + '\n')
        rc, out = build(build_x64, ROOT / 'selfhost/be/kernel_ir_hex.holy',
                        d / 'compiler')
        if rc:
            check('self-hosted IR compiler builds', False, out.strip()[-300:])
        else:
            r = subprocess.run([str(d / 'compiler'), str(src)], env=ENV,
                               capture_output=True, text=True, timeout=240)
            want = "error: builtin 'open' not in x64 subset at line 2"
            check('self-hosted IR refuses open',
                  r.returncode != 0 and want in r.stderr
                  and 'undefined label' not in r.stderr
                  and 'HSERR' not in r.stderr,
                  (r.stderr or r.stdout).strip()[-200:])

        # 4. the oracle: hosted code still opens, reads and writes a file.
        #    A refusal that leaked out of the freestanding branch would pass
        #    every check above and break every real program.
        prog = d / 'hosted.holy'
        target = d / 'opened.txt'
        prog.write_text('f = open("%s", "w")\nwrite(f, "hi")\nclose(f)\n'
                        'f = open("%s", "r")\nprint read(f)\nclose(f)\n'
                        % (target, target))
        rc, out = build(build_x64, prog, d / 'hosted')
        if rc:
            check('hosted open builds', False, out.strip()[-200:])
        else:
            r = subprocess.run([str(d / 'hosted')], capture_output=True,
                               text=True, timeout=60)
            check('hosted open still works',
                  r.returncode == 0 and r.stdout.strip() == 'hi',
                  repr(r.stdout[-80:]))

    print('%d/%d host-builtin refusal gates' % (checks - failed, checks))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
