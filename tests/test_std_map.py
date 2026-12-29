#!/usr/bin/env python3
"""Pure-hs std.map against Python dicts, on every hosted route."""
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

DICTS = [
    {},
    {'a': 1},
    {'b': 2, 'a': 1, 'c': 3},
    {'z': 26, 'y': 25, 'x': 24},
    {'k': -1, 'j': 0, 'i': 1},
    {'only': 7},
]
STRDICTS = [{'a': 'x'}, {'b': 'y', 'a': 'x'}, {}]
PAIRS = [[['x', 1], ['y', 2]], [['x', 1], ['x', 3]], [], [['a', 1], ['b', 2], ['a', 3]]]
WANTED = [['a', 'c'], [], ['nope'], ['z', 'y', 'x']]
MERGES = [
    ({'a': 1, 'b': 2}, {'b': 20, 'c': 30}),
    ({}, {'a': 1}),
    ({'a': 1}, {}),
    ({'a': 1}, {'a': 2}),
]
COUNTED = [['a', 'b', 'a', 'a', 'c'], [], ['x'], ['a', 'b', 'c']]


def canon(value):
    # every Dict result is compared by its sorted pairs: Dict printing order is
    # not part of the contract, the pairs are
    if isinstance(value, dict):
        return [[k, canon(value[k])] for k in sorted(value)]
    if isinstance(value, list):
        return [canon(v) for v in value]
    return value


def get_or(d, k, fallback):
    return d[k] if k in d else fallback


want = []
for d in DICTS:
    want.append(sorted(d))
    want.append([get_or(d, 'a', 0), get_or(d, 'zz', -1)])
    want.append(canon(d))
    want.append(canon(dict(d, extra=9)))
    want.append(canon({k: v for k, v in d.items() if k != 'a'}))
    want.append(canon(d))
for a, b in MERGES:
    want.append(canon({**a, **b}))
for d in DICTS:
    for wanted in WANTED:
        want.append(canon({k: v for k, v in d.items() if k in wanted}))
for pairs in PAIRS:
    merged = {}
    for k, v in pairs:
        merged[k] = v
    want.append(canon(merged))
for d in STRDICTS:
    want.append(canon({v: k for k, v in d.items()}))
for values in COUNTED:
    counts = {}
    for v in values:
        counts[v] = counts.get(v, 0) + 1
    want.append(canon(counts))

text = 'import std.map\nresults = []\n'
text += 'def canon(d):\n  return std.map.items(d)\n'
for d in DICTS:
    text += 'd = ' + json.dumps(d) + '\n'
    text += 'append(results, std.map.sorted_keys(d))\n'
    text += 'append(results, [std.map.get_or(d, "a", 0), std.map.get_or(d, "zz", -1)])\n'
    text += 'append(results, std.map.items(d))\n'
    text += 'append(results, std.map.items(std.map.put(d, "extra", 9)))\n'
    text += 'append(results, std.map.items(std.map.without(d, "a")))\n'
    text += 'append(results, std.map.items(d))\n'
for a, b in MERGES:
    text += ('append(results, std.map.items(std.map.merge(' + json.dumps(a) + ', '
             + json.dumps(b) + ')))\n')
for d in DICTS:
    for wanted in WANTED:
        text += ('append(results, std.map.items(std.map.pick(' + json.dumps(d) + ', '
                 + json.dumps(wanted) + ')))\n')
for pairs in PAIRS:
    text += ('append(results, std.map.items(std.map.from_items('
             + json.dumps(pairs) + ')))\n')
for d in STRDICTS:
    text += 'append(results, std.map.items(std.map.invert(' + json.dumps(d) + ')))\n'
for values in COUNTED:
    text += 'append(results, std.map.items(std.map.counts(' + json.dumps(values) + ')))\n'
# Int keys cannot ride in the JSON corpus above - json.dumps would write the key
# 1 as the Str "1" - so they are checked in the program, where the literal keeps
# its type on every route.
text += 'if std.map.invert({"a": 1}) != {1: "a"}:\n'
text += '  raise "std.map.invert Int key mismatch"\n'
text += 'if std.map.items(std.map.invert({"a": 1})) != [[1, "a"]]:\n'
text += '  raise "std.map.invert Int key items mismatch"\n'
text += 'if std.map.invert({"a": 1, "b": "y"}) != {1: "a", "y": "b"}:\n'
text += '  raise "std.map.invert mixed key mismatch"\n'
text += 'if std.map.counts([1, 2, 1]) != {1: 2, 2: 1}:\n'
text += '  raise "std.map.counts Int key mismatch"\n'
text += 'expected = ' + json.dumps(want) + '\n'
text += ('for i in range(len(expected)):\n'
         '  if results[i] != expected[i]:\n'
         '    print i\n'
         '    raise "std.map result mismatch"\n'
         'print len(results)\n')

RAISE_CASES = [
    # A Dict key is a Str or an Int. invert does not repeat that check - the
    # language cannot ask a value's type - so the refusal is the runtime's own.
    ('std.map.invert({"a": true})', 'dict key must be Str or Int'),
    ('std.map.invert({"a": [1]})', 'dict key must be Str or Int'),
]


def check_raises():
    for call, message in RAISE_CASES:
        prog = 'import std.map\n' + call + '\n'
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
    print('ok std.map raise paths', len(RAISE_CASES), 'cases (reference route)', flush=True)


def verify(label, r):
    assert r.returncode == 0, (label, r.returncode, r.stderr[-1500:])
    assert not r.stderr, (label, r.stderr[-1500:])
    assert r.stdout == str(len(want)) + '\n', (label, r.stdout[-2000:])
    print('ok std.map corpus', label, len(want), 'cases', flush=True)


with tempfile.TemporaryDirectory(prefix='hs-map-') as tmp:
    d = Path(tmp)
    source = d/'maps.holy'
    source.write_text(text, encoding='utf-8')
    verify('reference', subprocess.run([sys.executable, str(ROOT/'interp.py'), str(source)],
           env=env, capture_output=True, text=True, timeout=120))
    # The reference IR executor is independent of native code generation, and
    # std.map is pure, so it runs there too.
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
print(str(6 if '--skip-gcc' in sys.argv else 7) + '/7 std.map execution routes; ' + str(len(want)) + ' cases each')
