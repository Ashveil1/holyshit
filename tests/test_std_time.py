#!/usr/bin/env python3
"""Pure-hs std.time durations against Python, on every hosted route.

The module is about spans of milliseconds, so the reference here is plain
arithmetic and the same formatting rules written out again: 850ms, 1.2s, 3m04s,
2h05m. The module itself never calls ticks(), because the ast-x64 backend has no ticks
in its subset and would refuse to compile a module that mentions it; a caller
measures its own span where ticks exists.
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

SPANS = [0, 1, 7, 100, 999, 1000, 1001, 1234, 5999, 59999, 60000, 61000,
         184000, 3599999, 3600000, 3600001, 7500000, 86400000, -1, -1234,
         -61000, -3600000]


def parts(ms):
    left = abs(ms)
    h = left // 3600000
    left -= h * 3600000
    m = left // 60000
    left -= m * 60000
    s = left // 1000
    left -= s * 1000
    return {'h': h, 'm': m, 's': s, 'ms': left}


def pad2(n):
    return str(n) if n >= 10 else '0' + str(n)


def humanize(ms):
    if ms < 0:
        return '-' + humanize(-ms)
    if ms < 1000:
        return str(ms) + 'ms'
    if ms < 60000:
        whole = ms // 1000
        tenth = (ms - whole * 1000) // 100
        return str(whole) + '.' + str(tenth) + 's'
    p = parts(ms)
    if p['h'] == 0:
        return str(p['m']) + 'm' + pad2(p['s']) + 's'
    return str(p['h']) + 'h' + pad2(p['m']) + 'm'


want = []
for ms in SPANS:
    want.append(humanize(ms))
for ms in SPANS:
    p = parts(ms)
    want.append([p['h'], p['m'], p['s'], p['ms']])
for ms in SPANS:
    # truncated towards zero, the way int() reads a Float
    want.append(int(ms / 1000))
for count, ms in [(100, 2500), (0, 1000), (7, 0), (1, 1), (1000, 1)]:
    want.append(0 if ms <= 0 else int(count * 1000 / ms))
for h, m, s, ms in [(0, 0, 0, 0), (1, 1, 1, 1), (2, 30, 15, 500), (0, 0, 1, 999)]:
    want.append(h * 3600000 + m * 60000 + s * 1000 + ms)

text = 'import std.time\nresults = []\n'
for ms in SPANS:
    text += 'append(results, std.time.humanize(' + str(ms) + '))\n'
for ms in SPANS:
    text += ('p = std.time.parts(' + str(ms) + ')\n'
             'append(results, [p["h"], p["m"], p["s"], p["ms"]])\n')
for ms in SPANS:
    text += 'append(results, std.time.seconds(' + str(ms) + '))\n'
for count, ms in [(100, 2500), (0, 1000), (7, 0), (1, 1), (1000, 1)]:
    text += 'append(results, std.time.rate(' + str(count) + ', ' + str(ms) + '))\n'
for h, m, s, ms in [(0, 0, 0, 0), (1, 1, 1, 1), (2, 30, 15, 500), (0, 0, 1, 999)]:
    text += ('append(results, std.time.from_parts(' + str(h) + ', ' + str(m) + ', '
             + str(s) + ', ' + str(ms) + '))\n')
text += 'expected = ' + json.dumps(want) + '\n'
text += ('for i in range(len(expected)):\n'
         '  if results[i] != expected[i]:\n'
         '    print i\n'
         '    raise "std.time result mismatch"\n'
         'print len(results)\n')

def verify(label, r):
    assert r.returncode == 0, (label, r.returncode, r.stderr[-1500:])
    assert not r.stderr, (label, r.stderr[-1500:])
    assert r.stdout == str(len(want)) + '\n', (label, r.stdout[-2000:])
    print('ok std.time corpus', label, len(want), 'cases', flush=True)


with tempfile.TemporaryDirectory(prefix='hs-time-') as tmp:
    d = Path(tmp)
    source = d/'times.holy'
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
print(str(6 if '--skip-gcc' in sys.argv else 7) + '/7 std.time execution routes; ' + str(len(want)) + ' cases each')
