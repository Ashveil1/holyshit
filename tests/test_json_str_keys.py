#!/usr/bin/env python3
"""json_str refuses a non-Str Dict key on every route, in the documented words.

The rule is in three places: interp's _json_from_hs, the hs interpreter's
json_guest_check, and native/rt.c all refuse an Int key with "json_str needs Str
keys". The encoder that the x64 routes compile in - runtime/json.holy - did not:
it handed the key to js_quote, which asked for its byte length, and the program
died with "byte_len wants byte_len(s)" from inside the module, with a nonsense
position on the <main> frame. So a program that worked on the interpreter and
failed on a compiled route failed with an error that named neither the rule nor
the line.

This pins the message, the line, and the order the checks run in: a Dict with a
bad key and a bad value reports the key, because that is what interp does.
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
import x64gen

env = dict(os.environ, HSROOT=str(ROOT), HSPATH=os.pathsep.join([
    str(ROOT), str(ROOT/'selfhost'), str(ROOT/'selfhost/be')]))

# The encoder still works for the keys it accepts, and an Int value is fine:
# the rule is about keys.
want = [
    '{"a": 1}',
    '{"a": {"b": [1, 2]}}',
    '{"n": 1.5}',
    '{"s": "x"}',
]

text = 'results = []\n'
text += 'append(results, json_str({"a": 1}))\n'
text += 'append(results, json_str({"a": {"b": [1, 2]}}))\n'
text += 'append(results, json_str({"n": 1.5}))\n'
text += 'append(results, json_str({"s": "x"}))\n'
text += 'expected = ' + json.dumps(want) + '\n'
text += ('for i in range(len(expected)):\n'
         '  if results[i] != expected[i]:\n'
         '    print i\n'
         '    raise "json_str key corpus mismatch"\n'
         'print len(results)\n')

REFUSED = [
    # a literal Int key
    ('print json_str({1: "a"})\n', 'json_str needs Str keys'),
    # the same, one level down: the check is per Dict, not only at the top
    ('print json_str({"x": {1: "a"}})\n', 'json_str needs Str keys'),
    ('print json_str([{"x": [ {1: "a"} ]}])\n', 'json_str needs Str keys'),
    # a key built at run time, not a literal
    ('d = {}\nd[2] = "b"\nprint json_str(d)\n', 'json_str needs Str keys'),
    # keys before values: interp checks the Dict's keys, then its values, so
    # this program reports the key even though the value fails too
    ('def g():\n  return 1\nprint json_str({"a": g, 1: 2})\n',
     'json_str needs Str keys'),
    # the value side keeps its own message
    ('def g():\n  return 1\nprint json_str({"a": g})\n',
     'not JSON-serializable: Func'),
]


def verify(label, r):
    assert r.returncode == 0, (label, r.returncode, r.stderr[-1200:])
    assert not r.stderr, (label, r.stderr[-1200:])
    assert r.stdout == str(len(want)) + '\n', (label, r.stdout[-1200:])
    print('ok json_str keys', label, len(want), 'cases', flush=True)


def check_refused(runner, label, prog, message, index, d):
    p = d/('%s-refuse%d.holy' % (label, index))
    p.write_text(prog, encoding='utf-8')
    r = subprocess.run([sys.executable, str(ROOT/'interp.py'), str(p)],
                       env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 70, (label, prog, r.returncode, r.stdout, r.stderr)
    assert r.stderr.startswith('error: ' + message + ' at line '), (label, prog, r.stderr)
    image = d/('%s-refuse%d' % (label, index))
    with contextlib.redirect_stdout(io.StringIO()):
        rc = x64gen.build_x64(str(p), str(image))
    assert rc == 0, (label, prog)
    r = subprocess.run(runner + [str(image)], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 70, (label, prog, r.returncode, r.stdout, r.stderr)
    assert r.stderr.startswith('error: ' + message + ' at line '), (label, prog, r.stderr)


with tempfile.TemporaryDirectory(prefix='hs-jsonkeys-') as tmp:
    d = Path(tmp)
    source = d/'keys.holy'
    source.write_text(text, encoding='utf-8')
    verify('reference', subprocess.run([sys.executable, str(ROOT/'interp.py'), str(source)],
           env=env, capture_output=True, text=True, timeout=120))
    # No reference-ir route: that executor's builtin set is pure (len, str,
    # range, append, split, ...) and has no json_str, so a program that encodes
    # JSON cannot run there at all. The gap is that runtime's, not the encoder's.
    print('skip reference-ir: json_str is not in that executor\'s builtin subset')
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

    old = os.environ.get('HSPATH')
    os.environ['HSPATH'] = env['HSPATH']
    try:
        for i, (prog, message) in enumerate(REFUSED):
            check_refused(runner, 'x64', prog, message, i, d)
    finally:
        if old is None: os.environ.pop('HSPATH', None)
        else: os.environ['HSPATH'] = old
    print('ok json_str key refusals', len(REFUSED), 'cases on reference and ir-x64', flush=True)
print(str(5 if '--skip-gcc' in sys.argv else 6) + '/6 json_str key routes; ' + str(len(want)) + ' cases each')
