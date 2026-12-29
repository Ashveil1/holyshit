#!/usr/bin/env python3
"""Dict keys are Str or Int, and never Bool (2026-12-29).

The rule was in two places and only one of them said it: docs/errors.md has
carried `dict key must be Str or Int` all along, and the interpreter's _keyok
allows exactly that, with Bool excluded because True == 1 would alias the Int
key. The cheatsheet said "keys must be Str", which is the line that was wrong.
So this pins the contract the runtime already implements, on every route: an
Int key is a key, Str and Int keys that look alike are different keys, and Bool,
Float, List and null are refused in the same words everywhere.
"""
import contextlib
import io
import json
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

env = dict(os.environ, HSROOT=str(ROOT), HSPATH=os.pathsep.join([
    str(ROOT), str(ROOT/'selfhost'), str(ROOT/'selfhost/be')]))

want = [
    'a',            # d[1] on a literal with an Int key
    1,              # len
    True,           # 1 in d
    'b',            # assigned at an Int key
    'c',            # an Int key computed by arithmetic
    2,              # {"1": .., 1: ..} are two keys
    'str-one',      # the Str key of the same dict
    'int-one',      # the Int key of the same dict
    [3, 5, 7],      # sorted Int keys of a three-key dict
]

text = 'import std.list\nresults = []\n'
text += 'd = {1: "a"}\n'
text += 'append(results, d[1])\n'
text += 'append(results, len(d))\n'
text += 'append(results, 1 in d)\n'
text += 'e = {}\ne[2] = "b"\n'
text += 'append(results, e[2])\n'
text += 'f = {}\nf[1 + 1] = "c"\n'
text += 'append(results, f[2])\n'
text += 'g = {"1": "str-one", 1: "int-one"}\n'
text += 'append(results, len(g))\n'
text += 'append(results, g["1"])\n'
text += 'append(results, g[1])\n'
text += 'h = {7: "x", 3: "y", 5: "z"}\n'
text += 'append(results, std.list.sort(keys(h)))\n'
text += 'expected = ' + json.dumps(want) + '\n'
text += ('for i in range(len(expected)):\n'
         '  if results[i] != expected[i]:\n'
         '    print i\n'
         '    raise "dict key contract mismatch"\n'
         'print len(results)\n')

REFUSED = [
    ('d = {"a": 1}\nd[true] = 2\n', 'dict key must be Str or Int'),
    ('d = {}\nd[1.5] = 2\n', 'dict key must be Str or Int'),
    ('d = {}\nd[[1]] = 2\n', 'dict key must be Str or Int'),
    ('d = {}\nd[null] = 2\n', 'dict key must be Str or Int'),
    ('d = {"a": 1}\nprint d[true]\n', 'dict key must be Str or Int'),
]


def verify(label, r):
    assert r.returncode == 0, (label, r.returncode, r.stderr[-1200:])
    assert not r.stderr, (label, r.stderr[-1200:])
    assert r.stdout == str(len(want)) + '\n', (label, r.stdout[-1200:])
    print('ok dict keys', label, len(want), 'cases', flush=True)


with tempfile.TemporaryDirectory(prefix='hs-dictkey-') as tmp:
    d = Path(tmp)
    source = d/'keys.holy'
    source.write_text(text, encoding='utf-8')
    verify('reference', subprocess.run([sys.executable, str(ROOT/'interp.py'), str(source)],
           env=env, capture_output=True, text=True, timeout=120))
    old = os.environ.get('HSPATH')
    os.environ['HSPATH'] = env['HSPATH']
    try:
        interp.reset_parse_state()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            ir.run_module(ir.build_module(interp.parse_program(text)), str(d))
        verify('reference-ir', subprocess.CompletedProcess([], 0, output.getvalue(), ''))
    finally:
        if old is None: os.environ.pop('HSPATH', None)
        else: os.environ['HSPATH'] = old
    runner = []
    if platform.machine() not in ('x86_64', 'amd64'):
        qemu = shutil.which('qemu-x86_64')
        if not qemu:
            print('skip hosted x86 path routes: qemu-x86_64 unavailable')
            raise SystemExit(0)
        runner = [qemu]
    old = os.environ.get('HSPATH')
    os.environ['HSPATH'] = env['HSPATH']
    try:
        for label, build in [('ir-x64', x64gen.build_x64), ('ast-x64', x64gen.build_x64_ast)]:
            image = d/label
            with contextlib.redirect_stdout(io.StringIO()):
                rc = build(str(source), str(image))
            assert rc == 0 and image.exists(), label
            verify(label, subprocess.run(runner + [str(image)], env=env, capture_output=True, text=True, timeout=120))
    finally:
        if old is None: os.environ.pop('HSPATH', None)
        else: os.environ['HSPATH'] = old
    for label, src in [('seed-native', source), ('hs-interpreter', ROOT/'selfhost/be/irinterp_run.holy')]:
        image = d/label
        r = subprocess.run(runner + [str(ROOT/'bootstrap/hs-hosted-x86_64'), str(src), str(image)],
                           env=env, capture_output=True, text=True, timeout=300)
        assert r.returncode == 0 and image.exists(), (label, r.stdout[-500:], r.stderr[-500:])
        command = runner + [str(image)]
        if label == 'hs-interpreter': command.append(str(source))
        verify(label, subprocess.run(command, env=env, capture_output=True, text=True, timeout=120))
    if '--skip-gcc' not in sys.argv:
        verify('gcc-native', subprocess.run([sys.executable, str(ROOT/'hs.py'), 'run', str(source), '--backend', 'native'],
                env=env, capture_output=True, text=True, timeout=180))

    # the refusals: the same words on the interpreter and on a compiled route,
    # because a key rule that only one route enforces is not a rule
    old = os.environ.get('HSPATH')
    os.environ['HSPATH'] = env['HSPATH']
    try:
        for i, (prog, message) in enumerate(REFUSED):
            p = d/('refuse%d.holy' % i)
            p.write_text(prog, encoding='utf-8')
            r = subprocess.run([sys.executable, str(ROOT/'interp.py'), str(p)],
                               env=env, capture_output=True, text=True, timeout=60)
            assert r.returncode == 70, (prog, r.returncode, r.stdout, r.stderr)
            assert r.stderr.startswith('error: ' + message + ' at line '), (prog, r.stderr)
            image = d/('refuse%d' % i)
            with contextlib.redirect_stdout(io.StringIO()):
                rc = x64gen.build_x64(str(p), str(image))
            assert rc == 0, prog
            r = subprocess.run(runner + [str(image)], env=env, capture_output=True, text=True, timeout=60)
            assert r.returncode == 70, (prog, r.returncode, r.stdout, r.stderr)
            assert r.stderr.startswith('error: ' + message + ' at line '), (prog, r.stderr)
    finally:
        if old is None: os.environ.pop('HSPATH', None)
        else: os.environ['HSPATH'] = old
    print('ok dict key refusals', len(REFUSED), 'cases on reference and ir-x64', flush=True)
print(str(6 if '--skip-gcc' in sys.argv else 7) + '/7 dict-key routes; ' + str(len(want)) + ' cases each')
