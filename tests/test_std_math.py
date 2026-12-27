#!/usr/bin/env python3
"""Pure-hs std.math against Python, all hosted routes."""
import contextlib
import io
import json
import math
import os
from pathlib import Path
import platform
import random
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import interp
import ir
import x64gen

env = dict(os.environ, HSROOT=str(ROOT), HSPATH=os.pathsep.join([
    str(ROOT), str(ROOT/'selfhost'), str(ROOT/'selfhost/be')]))

rng = random.Random(27182)

# whole and fractional inputs, both signs, the .5 cases a rounding helper is
# actually asked about, and magnitudes where a Float seed could lose precision
num_cases = [0, 1, -1, 7, -7, 2.0, -2.0, 2.5, -2.5, 0.5, -0.5, 1.4999, -1.4999,
             3.0000001, -3.0000001, 1e9, -1e9, 123456.789, -123456.789,
             2 ** 40, -(2 ** 40), 0.1, -0.1]
for _ in range(12):
    num_cases.append(rng.randrange(-1000, 1000))
for _ in range(12):
    num_cases.append(round(rng.uniform(-1000, 1000), 3))
for _ in range(6):
    num_cases.append(rng.randrange(-100000, 100000) + 0.5)

sqrt_cases = [0, 1, 2, 4, 9, 0.25, 1e6, 1e12, 3.14159, 1e-6, 12345.6789]
for _ in range(10):
    sqrt_cases.append(round(rng.uniform(0.001, 1e6), 6))

gcd_cases = [(12, 18), (0, 5), (5, 0), (0, 0), (-12, 18), (12, -18), (-12, -18),
             (17, 5), (2 ** 40, 2 ** 20), (1, 1)]
for _ in range(10):
    gcd_cases.append((rng.randrange(-500, 500), rng.randrange(-500, 500)))

pow_cases = [(2, 10), (2, 0), (0, 0), (0, 5), (1, 100), (-1, 5), (-1, 4), (-2, 3),
             (10, 6), (2.5, 3), (-2.5, 2), (3, 1)]
for _ in range(8):
    pow_cases.append((rng.randrange(-5, 6), rng.randrange(0, 8)))

clamp_cases = [(5, 0, 10), (-5, 0, 10), (15, 0, 10), (5, 5, 5), (5.5, 0.5, 4.5),
               (-0.5, 0, 1), (10 ** 9, -10 ** 9, 10 ** 9)]
for _ in range(8):
    lo = rng.randrange(-50, 0)
    hi = rng.randrange(0, 50)
    clamp_cases.append((rng.randrange(-100, 100), lo, hi))


def pyround(x):
    # half away from zero, which is what std.math.round documents
    return math.floor(x + 0.5) if x >= 0 else math.ceil(x - 0.5)


want = []
for x in num_cases:
    want.append(math.floor(x))
    want.append(math.ceil(x))
    want.append(pyround(x))
    want.append((x > 0) - (x < 0))
for x, lo, hi in clamp_cases:
    want.append(max(lo, min(hi, x)))
for a, b in gcd_cases:
    want.append(math.gcd(abs(a), abs(b)))
for x, n in pow_cases:
    want.append(x ** n)
sqrt_want = [math.sqrt(x) for x in sqrt_cases]


def lit(value):
    # hs string escapes cover only \n \t \r \" \\ \0; the corpus avoids
    # other control characters and emits Unicode literally.
    return json.dumps(value, ensure_ascii=False)


def lit_num(x):
    # an Int literal must stay an Int: json.dumps(2.0) is "2.0", which the
    # language parses as Float, and that is what these cases mean
    if isinstance(x, bool):
        return 'true' if x else 'false'
    if isinstance(x, int):
        return str(x)
    return repr(float(x))


text = 'import std.math\nresults = []\n'
for x in num_cases:
    text += 'append(results, std.math.floor(' + lit_num(x) + '))\n'
    text += 'append(results, std.math.ceil(' + lit_num(x) + '))\n'
    text += 'append(results, std.math.round(' + lit_num(x) + '))\n'
    text += 'append(results, std.math.sign(' + lit_num(x) + '))\n'
for x, lo, hi in clamp_cases:
    text += 'append(results, std.math.clamp(' + lit_num(x) + ', ' + lit_num(lo) + ', ' + lit_num(hi) + '))\n'
for a, b in gcd_cases:
    text += 'append(results, std.math.gcd(' + lit_num(a) + ', ' + lit_num(b) + '))\n'
for x, n in pow_cases:
    text += 'append(results, std.math.pow(' + lit_num(x) + ', ' + lit_num(n) + '))\n'
text += 'expected = ' + lit(want) + '\n'
text += 'for i in range(len(expected)):\n'
text += '  if results[i] != expected[i]:\n'
text += '    print i\n'
text += '    print results[i]\n'
text += '    print expected[i]\n'
text += '    raise "std.math result mismatch"\n'
# a square root is a Float, so it is checked by relative closeness rather than
# by equality: two correct Newton runs may differ in the last bit
text += 'roots = []\n'
for x in sqrt_cases:
    text += 'append(roots, std.math.sqrt(' + lit_num(x) + '))\n'
text += 'root_want = ' + lit([float(v) for v in sqrt_want]) + '\n'
text += 'for i in range(len(root_want)):\n'
text += '  slack = 0.000000001 * (1.0 + root_want[i])\n'
text += '  diff = roots[i] - root_want[i]\n'
text += '  if diff < 0:\n'
text += '    diff = 0.0 - diff\n'
text += '  if diff > slack:\n'
text += '    print i\n'
text += '    print roots[i]\n'
text += '    print root_want[i]\n'
text += '    raise "std.math sqrt mismatch"\n'
text += 'print len(results) + len(roots)\n'

RAISE_CASES = [
    ('std.math.sqrt(-1)', 'std.math.sqrt: negative argument'),
    ('std.math.clamp(1, 5, 0)', 'std.math.clamp: lo is greater than hi'),
]

total = len(want) + len(sqrt_want)


def check_raises():
    for call, message in RAISE_CASES:
        prog = 'import std.math\n' + call + '\n'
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
    print('ok std.math raise paths', len(RAISE_CASES), 'cases (reference route)', flush=True)


def verify(label, r):
    assert r.returncode == 0, (label, r.returncode, r.stderr[-1500:])
    assert not r.stderr, (label, r.stderr[-1500:])
    assert r.stdout == str(total) + '\n', (label, r.stdout[-2000:])
    print('ok std.math corpus', label, total, 'cases', flush=True)


with tempfile.TemporaryDirectory(prefix='hs-math-') as tmp:
    d = Path(tmp)
    source = d/'maths.holy'
    source.write_text(text, encoding='utf-8')
    verify('reference', subprocess.run([sys.executable, str(ROOT/'interp.py'), str(source)],
           env=env, capture_output=True, text=True, timeout=120))
    # The reference IR executor is independent of native code generation.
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
print(str(6 if '--skip-gcc' in sys.argv else 7) + '/7 std.math execution routes; ' + str(total) + ' cases each')
