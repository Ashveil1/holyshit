#!/usr/bin/env python3
"""Pure-hs std.set against Python sets, on every hosted route."""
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
import x64gen

env = dict(os.environ, HSROOT=str(ROOT), HSPATH=os.pathsep.join([
    str(ROOT), str(ROOT/'selfhost'), str(ROOT/'selfhost/be')]))

LISTS = [
    [],
    ['a'],
    ['b', 'a'],
    ['a', 'b', 'a', 'b'],
    ['z', 'y', 'x'],
    ['only'],
]
PAIRS = [
    (['a', 'b'], ['b', 'c']),
    ([], ['a']),
    (['a'], []),
    (['a', 'b'], ['a', 'b']),
    (['x', 'y', 'z'], ['y']),
]
PROBES = ['a', 'zz', 'b']


def canon(value):
    if isinstance(value, list):
        return [canon(v) for v in value]
    return value


want = []
for xs in LISTS:
    s = set(xs)
    want.append(sorted(s))
    want.append(len(s))
    for p in PROBES:
        want.append(p in s)
    want.append(len(s) == 0)
for a, b in PAIRS:
    sa, sb = set(a), set(b)
    want.append(sorted(sa | sb))
    want.append(sorted(sa & sb))
    want.append(sorted(sa - sb))
    want.append(sa <= sb)
    want.append(sa == sb)

text = 'import std.set\nresults = []\n'
for xs in LISTS:
    text += 's = std.set.from_list(' + json.dumps(xs) + ')\n'
    text += 'append(results, std.set.to_list(s))\n'
    text += 'append(results, std.set.size(s))\n'
    for p in PROBES:
        text += 'append(results, std.set.has_member(s, ' + json.dumps(p) + '))\n'
    text += 'append(results, std.set.is_empty(s))\n'
for a, b in PAIRS:
    text += ('a = std.set.from_list(' + json.dumps(a) + ')\n'
             'b = std.set.from_list(' + json.dumps(b) + ')\n')
    text += 'append(results, std.set.to_list(std.set.union(a, b)))\n'
    text += 'append(results, std.set.to_list(std.set.intersect(a, b)))\n'
    text += 'append(results, std.set.to_list(std.set.difference(a, b)))\n'
    text += 'append(results, std.set.subset(a, b))\n'
    text += 'append(results, std.set.equals(a, b))\n'
# the argument is untouched: add and remove return copies
text += 'base = std.set.from_list(["a", "b"])\n'
text += 'append(results, std.set.to_list(std.set.add(base, "c")))\n'
text += 'append(results, std.set.to_list(base))\n'
text += 'append(results, std.set.to_list(std.set.remove(base, "a")))\n'
text += 'append(results, std.set.to_list(base))\n'
want.append(['a', 'b', 'c'])
want.append(['a', 'b'])
want.append(['b'])
want.append(['a', 'b'])

# Int members cannot ride in the JSON corpus above (json.dumps would write 1 as
# "1"), so they are checked in the program, where the literal keeps its type.
text += 'if std.set.to_list(std.set.from_list([3, 1, 2, 1])) != [1, 2, 3]:\n'
text += '  raise "std.set Int members mismatch"\n'
text += 'if not std.set.has_member(std.set.from_list([1]), 1):\n'
text += '  raise "std.set Int membership mismatch"\n'
text += 'if std.set.to_list(std.set.union(std.set.from_list([1]), std.set.from_list([2]))) != [1, 2]:\n'
text += '  raise "std.set Int union mismatch"\n'
text += 'expected = ' + json.dumps(want) + '\n'
text += ('for i in range(len(expected)):\n'
         '  if results[i] != expected[i]:\n'
         '    print i\n'
         '    raise "std.set result mismatch"\n'
         'print len(results)\n')

RAISE_CASES = [
    # A Bool member would alias the Int member 1, so the runtime refuses it.
    ('std.set.from_list([true])', 'dict key must be Str or Int'),
]


def check_raises():
    for call, message in RAISE_CASES:
        prog = 'import std.set\n' + call + '\n'
        with tempfile.NamedTemporaryFile('w', suffix='.holy', delete=False) as f:
            f.write(prog)
            path = f.name
        try:
            r = subprocess.run([sys.executable, str(ROOT/'interp.py'), path],
                               env=env, capture_output=True, text=True, timeout=30)
        finally:
            os.unlink(path)
        assert r.returncode == 70, (call, r.returncode, r.stdout, r.stderr)
        assert r.stderr.startswith('error: ' + message + ' at line '), (call, r.stderr)
    print('ok std.set raise paths', len(RAISE_CASES), 'cases (reference route)', flush=True)


def verify(label, r):
    assert r.returncode == 0, (label, r.returncode, r.stderr[-1500:])
    assert not r.stderr, (label, r.stderr[-1500:])
    print('ok std.set corpus', label, len(want), 'cases', flush=True)


with tempfile.TemporaryDirectory(prefix='hs-set-') as tmp:
    d = Path(tmp)
    source = d/'sets.holy'
    source.write_text(text, encoding='utf-8')

    verify('reference', subprocess.run([sys.executable, str(ROOT/'interp.py'), str(source)],
           env=env, capture_output=True, text=True, timeout=120))
    # The reference IR executor is independent of native code generation, and
    # std.set is pure, so it runs there too.
    import ir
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
check_raises()
print(str(6 if '--skip-gcc' in sys.argv else 7) + '/7 std.set execution routes; ' + str(len(want)) + ' cases each')
