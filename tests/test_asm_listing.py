#!/usr/bin/env python3
"""HS_DUMP_ASM writes a readable listing of the emitted code.

A codegen defect is invisible from the outside: the trace printer once read a
call-site slot that no emission filled, and finding which emission should have
filled it took probing at the program's behaviour because there was no way to
read the instruction stream. With HS_DUMP_ASM=<path> the build writes every
assembler call out in order, with the byte offset it landed at, and a comment
at each function boundary so a call target can be recognised.

The listing is a wrapper around the assembler, so it must not change the code:
the same program built with and without the variable has to produce the same
bytes.
"""
import io
import contextlib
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
        plain = d/'plain'
        with contextlib.redirect_stdout(io.StringIO()):
            rc = x64gen.build_x64(str(source), str(plain))
        assert rc == 0, 'plain build failed'
        assert not (d/'plain.asm').exists()

        dump = d/'plain.asm'
        os.environ['HS_DUMP_ASM'] = str(dump)
        try:
            traced = d/'traced'
            with contextlib.redirect_stdout(io.StringIO()):
                rc = x64gen.build_x64(str(source), str(traced))
            assert rc == 0, 'traced build failed'
        finally:
            os.environ.pop('HS_DUMP_ASM', None)
    finally:
        if old is None: os.environ.pop('HSPATH', None)
        else: os.environ['HSPATH'] = old

    # the listing does not change what is emitted
    assert plain.read_bytes() == traced.read_bytes(), 'the listing changed the image'

    text = dump.read_text(encoding='utf-8')
    lines = text.splitlines()
    assert lines, 'the listing is empty'
    print('ok listing wrote', len(lines), 'lines', flush=True)

    # a comment at each function boundary, naming the function and its file
    funcs = [l for l in lines if '; function ' in l]
    assert funcs, 'no function comments in the listing'
    assert any('add1' in l for l in funcs), 'the program function is missing'
    # the private <json> module is compiled into the same image, so it shows too
    assert any('js_encode' in l for l in funcs), 'the <json> entries are missing'
    print('ok listing names', len(funcs), 'functions', flush=True)

    # offsets never go backwards, and every line is "<hex offset>  <call>(...)"
    last = -1
    for l in lines:
        m = re.match(r'^([0-9a-f]{8})  (; |[A-Za-z_][A-Za-z0-9_]*\()', l)
        assert m, 'unreadable listing line: ' + l
        off = int(m.group(1), 16)
        assert off >= last, ('offset went backwards at ' + l)
        last = off
    print('ok listing offsets are monotonic', flush=True)

    # the calls the program makes are in there by name
    calls = [l for l in lines if re.search(r'  call\(', l)]
    assert calls, 'no call instructions in the listing'
    print('ok listing shows', len(calls), 'call instructions', flush=True)

    # and the program still runs the same either way
    out_plain = subprocess.run(runner + [str(plain)], env=env, capture_output=True, text=True, timeout=120)
    out_traced = subprocess.run(runner + [str(traced)], env=env, capture_output=True, text=True, timeout=120)
    assert out_plain.returncode == 0 and out_plain.stdout == '42\n{"a": 1}\n', out_plain
    assert out_traced.stdout == out_plain.stdout, (out_traced.stdout, out_plain.stdout)
    print('ok the program runs the same with and without the listing', flush=True)

print('5/5 listing checks')
