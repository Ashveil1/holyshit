#!/usr/bin/env python3
"""C16: unbound global/local read parity on every hosted execution route.

The documented invariant (docs/x64-subset.md): "Reading a never-assigned
variable = `unknown variable` error (not garbage)".  The reference interp,
reference-ir, ast-x64, hs-interpreter and gcc-native routes enforce it;
the IR raw int-slot optimization (ivars) read slots without the UNBOUND
check, so ir-x64 and seed-native silently returned the raw fill instead
when a name's only store sat on a path that had not executed
(`if false: x = 1` then `print x` printed `11`; `y = y + 1` on a
never-assigned y was silently accepted; `print z` before `z = 3`
printed `11`; same for a function-local dead-branch store).

Each negative case below must fail on every route exactly like the
reference interp: prior stdout flushed, then stderr
`error: unknown variable '<name>' at line N` and exit 1.  Each positive
case must produce byte-identical stdout on every route (loop counters and
dominated stores stay on the fast path).

Routes: reference interp, reference-ir, ir-x64, ast-x64, seed-native,
hs-interpreter, and gcc-native when the gc toolchain is available
(7/7, else 6/7 with --skip-gcc or no gc.h).
"""
import contextlib
import io
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import interp
import ir
import x64gen

env = dict(os.environ, HSROOT=str(ROOT),
           HSPATH=os.pathsep.join([str(ROOT), str(ROOT / 'selfhost'), str(ROOT / 'selfhost/be')]))

# (name, source, expected stdout, expected stderr last line, expected rc)
NEG = [
    ('dead_branch',
     'if false:\n  x = 1\nprint "before"\nprint x\nprint "after"\n',
     'before\n', "error: unknown variable 'x' at line 4", 70),
    ('aug_unbound',
     'print "before"\ny = y + 1\nprint "after"\n',
     'before\n', "error: unknown variable 'y' at line 2", 70),
    ('read_before_store',
     'print z\nz = 3\nprint "after"\n',
     '', "error: unknown variable 'z' at line 1", 70),
    ('fn_dead_branch',
     'def f():\n  if false:\n    q = 1\n  return q\nprint f()\n',
     '', "error: unknown variable 'q' at line 4", 70),
]
POS = [
    ('while_store',
     'i = 0\nwhile i < 1:\n  w = 5\n  i = i + 1\nprint w\n', '5\n'),
    ('for_counter',
     'for i in range(3):\n  print i\nprint "done"\n', '0\n1\n2\ndone\n'),
    ('loop_accum',
     't = 0\nfor i in range(3):\n  t = t + i\nprint t\n', '3\n'),
    ('both_branches',
     'if false:\n  v = 1\nelse:\n  v = 2\nprint v\n', '2\n'),
    ('store_then_read',
     'g = 7\nprint g\n', '7\n'),
]


def run_routes(d, src_path, text):
    """Run one program on every route; returns {label: (rc, stdout, stderr-lastline)}."""
    res = {}
    r = subprocess.run([sys.executable, str(ROOT / 'interp.py'), str(src_path)],
                       env=env, capture_output=True, timeout=300)
    res['reference'] = (r.returncode, r.stdout,
                        r.stderr.decode('utf8', 'replace').strip().splitlines()[0] if r.stderr else '')

    old = os.environ.get('HSPATH')
    os.environ['HSPATH'] = env['HSPATH']
    try:
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                ir.run_module(ir.build_module(interp.parse_program(text)), str(d))
            res['reference-ir'] = (0, out.getvalue().encode(), '')
        except interp.HSErr as e:
            res['reference-ir'] = (70, out.getvalue().encode(), str(e))

        runner = []
        if platform.machine() not in ('x86_64', 'amd64'):
            q = shutil.which('qemu-x86_64')
            if not q:
                print('skip: qemu-x86_64 unavailable')
                raise SystemExit(0)
            runner = [q]
        for label, build in [('ir-x64', x64gen.build_x64), ('ast-x64', x64gen.build_x64_ast)]:
            image = d / label
            with contextlib.redirect_stdout(io.StringIO()):
                rc = build(str(src_path), str(image))
            assert rc == 0 and image.exists(), label
            r = subprocess.run(runner + [str(image)], env=env, capture_output=True, timeout=300)
            # the first stderr line, not the last: an uncaught error prints its
        # call chain after the message now, so the message is the first line
        res[label] = (r.returncode, r.stdout,
                          r.stderr.decode('utf8', 'replace').strip().splitlines()[0] if r.stderr else '')
    finally:
        if old is None:
            os.environ.pop('HSPATH', None)
        else:
            os.environ['HSPATH'] = old

    for label, src in [('seed-native', src_path), ('hs-interpreter', ROOT / 'selfhost/be/irinterp_run.holy')]:
        image = d / label
        r = subprocess.run(runner + [str(ROOT / 'bootstrap/hs-hosted-x86_64'), str(src), str(image)],
                           env=env, capture_output=True, text=True, timeout=600)
        assert r.returncode == 0 and image.exists(), (label, r.stdout[-500:], r.stderr[-500:])
        cmd = runner + [str(image)]
        if label == 'hs-interpreter':
            cmd.append(str(src_path))
        r = subprocess.run(cmd, env=env, capture_output=True, timeout=600)
        res[label] = (r.returncode, r.stdout,
                      r.stderr.decode('utf8', 'replace').strip().splitlines()[0] if r.stderr else '')

    have_gcc = (shutil.which('gcc') and
                (os.path.exists('/usr/include/gc.h') or os.environ.get('CPATH')))
    if '--skip-gcc' not in sys.argv and have_gcc:
        r = subprocess.run([sys.executable, str(ROOT / 'hs.py'), 'run', str(src_path), '--backend', 'native'],
                           env=env, capture_output=True, timeout=600)
        res['gcc-native'] = (r.returncode, r.stdout,
                             r.stderr.decode('utf8', 'replace').strip().splitlines()[0] if r.stderr else '')
    return res


for name, text, want_out, want_err, want_rc in NEG:
    with tempfile.TemporaryDirectory(prefix='hs-unbound-') as tmp:
        d = Path(tmp)
        p = d / 'prog.holy'
        p.write_text(text)
        res = run_routes(d, p, text)
        for label, (rc, out, err) in res.items():
            assert rc == want_rc, (name, label, 'rc', rc, out, err)
            assert out.decode() == want_out, (name, label, 'stdout', out)
            assert err == want_err, (name, label, 'stderr', err)
        print('ok unbound', name, '-', len(res), 'routes raise like interp', flush=True)

for name, text, want_out in POS:
    with tempfile.TemporaryDirectory(prefix='hs-bound-') as tmp:
        d = Path(tmp)
        p = d / 'prog.holy'
        p.write_text(text)
        res = run_routes(d, p, text)
        for label, (rc, out, err) in res.items():
            assert rc == 0 and not err, (name, label, rc, err)
            assert out.decode() == want_out, (name, label, 'stdout', out)
        print('ok bound', name, '-', len(res), 'routes byte-identical', flush=True)

print('ok unbound-read parity: %d negative + %d positive cases aligned on all routes'
      % (len(NEG), len(POS)))
