#!/usr/bin/env python3
"""Kernel ELF identity: the ported kernel backends against the reference.

Builds selfhost/be/kernel_hex.holy (the AST kernel route) and
selfhost/be/kernel_ir.holy (the IR kernel route) with the pinned seed,
compiles kernel programs with each, and compares the bytes to what x64gen
produces for the same source on the matching backend. No QEMU, no disk, no
boot: this is the check that catches a port gap in the shared emitter, which
is where they hide - twice in one day, once on each route.

Run: python3 tests/test_kernel_elf_identity.py [--skip-compiler-build]

A mismatch is reported loudly and with the numbers that make it diagnosable:
the two sizes, the delta, how many bytes differ, and where the first one is.
"""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import x64gen

ENV = dict(os.environ, HSROOT=str(ROOT), HSPATH=os.pathsep.join([
    str(ROOT), str(ROOT/'selfhost'), str(ROOT/'selfhost/be')]))

# (label, the driver that is the ported route, whether it is the IR backend,
# does the driver write its image to a path or print it as hex)
ROUTES = [
    ('ast', 'selfhost/be/kernel_hex.holy', False, False),
    ('ir', 'selfhost/be/kernel_ir.holy', True, True),
]

# A small program with one imported module, and one with five: the loader is
# what the port got wrong the first time this failed, and a single-import
# program would still have caught it.
PROGRAMS = ['kernel/kframebuffer_demo.holy', 'kernel/kconsole_fixed.holy']


def reference_elf(source, out, ir):
    with contextlib.redirect_stdout(io.StringIO()):
        rc = x64gen.build_xkernel(str(source), str(out), ir_backend=ir)
    assert rc == 0, f'reference build failed for {source}'
    assert out.exists() and out.stat().st_size, f'reference build wrote nothing for {source}'
    return out.read_bytes()


def ported_compiler(d, label, src):
    compiler = d/f'compiler-{label}'
    r = subprocess.run([str(ROOT/'bootstrap/hs-hosted-x86_64'), str(ROOT/src), str(compiler)],
                       env=ENV, capture_output=True, text=True, timeout=600)
    assert r.returncode == 0 and compiler.exists(), \
        f'building {src} with the pinned seed failed: {r.stderr[-800:]}'
    return compiler


def ported_elf(compiler, source, writes_file, work):
    if writes_file:
        out = work/f'{source.stem}.{work.name}.elf'
        r = subprocess.run([str(compiler), str(source), str(out)], env=ENV,
                           capture_output=True, text=True, timeout=600)
        assert r.returncode == 0, f'ported compiler failed on {source}: {r.stderr[-800:]}'
        assert out.exists() and out.stat().st_size, f'ported compiler wrote nothing for {source}'
        return out.read_bytes()
    r = subprocess.run([str(compiler), str(source)], env=ENV,
                       capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, f'ported compiler failed on {source}: {r.stderr[-800:]}'
    text = ''.join(r.stdout.split())
    assert text, f'ported compiler printed no image for {source}'
    return bytes.fromhex(text)


def describe_mismatch(got, want):
    """The numbers worth having in the failure: sizes, count, first offset."""
    lines = [f'  size: ported {len(got)} bytes, reference {len(want)} bytes, '
             f'delta {len(got) - len(want):+d}']
    if len(got) != len(want):
        lines.append('  a size difference means the two backends emitted different code or '
                     'different rodata, not just a relocated one')
    common = min(len(got), len(want))
    diffs = [i for i in range(common) if got[i] != want[i]]
    lines.append(f'  differing bytes: {len(diffs)} of {common} compared')
    if diffs:
        i = diffs[0]
        lines.append(f'  first at offset {i} (0x{i:x}): ported {got[i]:#04x}, reference {want[i]:#04x}')
        lo = max(0, i - 16)
        lines.append(f'  ported    {got[lo:i + 16].hex()}')
        lines.append(f'  reference {want[lo:i + 16].hex()}')
        # a shifted region shows up as a run of diffs starting at one offset
        if len(diffs) > 8:
            lines.append(f'  diffs from offset {diffs[0]} to {diffs[-1]} '
                         f'({diffs[-1] - diffs[0] + 1} bytes spanned)')
    return '\n'.join(lines)


def main():
    skip_build = '--skip-compiler-build' in sys.argv
    subprocess.run(['sha256sum', '-c', 'SHA256SUMS'], cwd=ROOT/'bootstrap',
                   env=ENV, capture_output=True, check=True, timeout=30)
    checked = 0
    failed = 0
    with tempfile.TemporaryDirectory(prefix='hs-kelf-') as tmp:
        d = Path(tmp)
        for label, src, ir, writes_file in ROUTES:
            compiler = None if skip_build else ported_compiler(d, label, src)
            for rel in PROGRAMS:
                source = ROOT/rel
                want = reference_elf(source, d/f'{source.stem}.{label}.ref.elf', ir)
                work = d/f'{source.stem}-{label}'
                work.mkdir()
                got = ported_elf(compiler, source, writes_file, work)
                checked += 1
                if got != want:
                    failed += 1
                    print(f'FAIL {rel} [{label}]: the ported kernel backend does not reproduce '
                          f'the reference ELF', flush=True)
                    print(describe_mismatch(got, want), flush=True)
                    print('  This is a port gap in the shared emitter, not a test artefact: '
                          'fix selfhost/be/be.holy (via postport.patch, then mkbe) and re-pin '
                          'the seed.', flush=True)
                    continue
                print(f'ok   {rel} [{label}] ported and reference ELF identical, {len(got)} bytes',
                      flush=True)
    if failed:
        print(f'{checked - failed}/{checked} kernel programs identical byte for byte; '
              f'{failed} route(s) differ', flush=True)
        return 1
    print(f'{checked}/{checked} kernel programs identical byte for byte on both routes; '
          f'no QEMU, no disk', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
