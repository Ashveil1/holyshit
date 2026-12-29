#!/usr/bin/env python3
"""scripts/asm-listing.py writes a readable listing of the emitted code.

A codegen defect is invisible from the outside: the trace printer once read a
call-site slot that no emission filled, and finding which emission should have
filled it took probing at the program's behaviour because there was no way to
read the instruction stream.

The wrapper lives in Python rather than in x64.py because the emitter is
translated to the hs compiler and that parser rejects *args/**kwargs, which a
generic forwarding wrapper needs. So the listing is a tool that wraps the class,
not a mode inside it - which also means it cannot change what the compiler does.
"""
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import x64gen

env = dict(os.environ, HSROOT=str(ROOT), HSPATH=os.pathsep.join([
    str(ROOT), str(ROOT/'selfhost'), str(ROOT/'selfhost/be')]))

PROG = '''def add1(x):
  return x + 1
print add1(41)
print json_str({"a": 1})
'''

with tempfile.TemporaryDirectory(prefix='hs-listing-') as tmp:
    d = Path(tmp)
    source = d/'listing.holy'
    source.write_text(PROG, encoding='utf-8')
    listing = d/'listing.asm'

    old = os.environ.get('HSPATH')
    os.environ['HSPATH'] = env['HSPATH']
    try:
        with open(os.devnull, 'w') as sink:
            r = subprocess.run([sys.executable, str(ROOT/'scripts/asm-listing.py'),
                                str(source), str(listing)],
                               env=env, stdout=sink, stderr=subprocess.PIPE, text=True, timeout=180)
        assert r.returncode == 0, ('asm-listing.py failed', r.returncode, r.stderr[-800:])
        plain = d/'plain'
        import io
        import contextlib
        with contextlib.redirect_stdout(io.StringIO()):
            rc = x64gen.build_x64(str(source), str(plain))
        assert rc == 0, 'plain build failed'
    finally:
        if old is None: os.environ.pop('HSPATH', None)
        else: os.environ['HSPATH'] = old

    assert listing.exists(), 'no listing written'
    # the listing does not change what is emitted
    traced = Path(str(listing) + '.bin')
    assert traced.exists(), 'the script did not leave its image behind'
    assert plain.read_bytes() == traced.read_bytes(), 'the listing changed the image'

    lines = listing.read_text(encoding='utf-8').splitlines()
    assert lines, 'the listing is empty'
    print('ok listing wrote', len(lines), 'lines', flush=True)

    funcs = [l for l in lines if '; function ' in l]
    assert funcs, 'no function comments in the listing'
    assert any('add1' in l for l in funcs), 'the program function is missing'
    assert any('js_encode' in l for l in funcs), 'the <json> entries are missing'
    print('ok listing names', len(funcs), 'functions', flush=True)

    last = -1
    for l in lines:
        m = re.match(r'^([0-9a-f]{8})  (; |[A-Za-z_][A-Za-z0-9_]*\()', l)
        assert m, 'unreadable listing line: ' + l
        off = int(m.group(1), 16)
        assert off >= last, ('offset went backwards at ' + l)
        last = off
    print('ok listing offsets are monotonic', flush=True)

    calls = [l for l in lines if re.search(r'  call\(', l)]
    assert calls, 'no call instructions in the listing'
    print('ok listing shows', len(calls), 'call instructions', flush=True)

    runner = []
    if platform.machine() not in ('x86_64', 'amd64'):
        qemu = shutil.which('qemu-x86_64')
        if not qemu:
            print('skip running the image: qemu-x86_64 unavailable')
            raise SystemExit(0)
        runner = [qemu]
    out_plain = subprocess.run(runner + [str(plain)], env=env, capture_output=True, text=True, timeout=120)
    out_traced = subprocess.run(runner + [str(traced)], env=env, capture_output=True, text=True, timeout=120)
    assert out_plain.returncode == 0 and out_plain.stdout == '42\n{"a": 1}\n', out_plain
    assert out_traced.stdout == out_plain.stdout, (out_traced.stdout, out_plain.stdout)
    print('ok the program runs the same with and without the listing', flush=True)

print('5/5 listing checks')
