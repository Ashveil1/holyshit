#!/usr/bin/env python3
"""Cache keys cover what an artifact is built from (B65).

hs.py decides whether to reuse a cached binary three times: the self-hosted
compiler ELF, the JIT driver, and the x64 binary of a single-file program. A key
that omits an input serves a binary the current tree would not have produced,
and every gate that runs through it then reports on code that no longer exists -
the quiet kind of wrong, because nothing fails.

The cases are written against the key functions rather than against a build: a
key is a pure function of the tree, so the property to pin is "this input
changes the key" and "this unrelated file does not". Each case names the input
it perturbs, so a failure says which dependency the key dropped.

This half is portable and runs on any host. The end-to-end half - two real
builds of a real tree, and the refusal path - needs a host that can execute the
compiler it builds, so it lives in tests/test_cache_keys_build.py.
"""
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_hs():
    spec = importlib.util.spec_from_file_location("hs_under_test", ROOT / "hs.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


hs = load_hs()

COMPILER = ("hs.py", "interp.py", "ir.py", "iropt.py", "irx64.py", "x64gen.py",
            "x64.py", "gcrt.py")
SELFHOST = ("selfhost/cc.holy", "selfhost/asm.holy", "selfhost/parselib.holy",
            "selfhost/lexlib.holy", "selfhost/be/jit_run.holy",
            "selfhost/be/codegen.holy")


def make_tree(d):
    """A small tree with the shape the key functions read."""
    t = Path(d)
    for rel in COMPILER + SELFHOST:
        f = t / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("// %s\n" % rel)
    seed = t / "bootstrap" / "hs-hosted-x86_64"
    seed.parent.mkdir(parents=True, exist_ok=True)
    seed.write_bytes(b"seed-v1")
    (t / "docs").mkdir(exist_ok=True)
    (t / "docs" / "testing.md").write_text("# testing\n")
    return t


fails = 0
total = 0


def check(label, got, want):
    global fails, total
    total += 1
    if got == want:
        print("ok   %s" % label)
    else:
        fails += 1
        print("FAIL %s: got %r want %r" % (label, got, want))


def differs(label, before, after):
    check(label, after != before, True)


with tempfile.TemporaryDirectory(prefix="cachekeys-") as d:
    t = make_tree(d)

    # 1. the keys are stable when nothing changed
    check("cc key is stable", hs._cc_key(str(t)), hs._cc_key(str(t)))
    check("jit key is stable", hs._jit_key(str(t)), hs._jit_key(str(t)))

    # 2. the two inputs the old keys ignored. These are the bug as cases: the
    # cc ELF is built by the interpreter, and the jit driver is built from
    # jit_run.holy, so a change to either must produce a different key.
    before = hs._cc_key(str(t))
    (t / "interp.py").write_text("// interp, changed\n")
    differs("cc key changes when interp.py changes", before, hs._cc_key(str(t)))

    before = hs._jit_key(str(t))
    (t / "selfhost" / "be" / "jit_run.holy").write_text("// jit_run, changed\n")
    differs("jit key changes when jit_run.holy changes", before, hs._jit_key(str(t)))

    # 3. a selfhost module the compiler reads, and the seed the driver is built by
    before = hs._cc_key(str(t))
    (t / "selfhost" / "be" / "codegen.holy").write_text("// codegen, changed\n")
    differs("cc key changes when a selfhost module changes", before, hs._cc_key(str(t)))

    before = hs._jit_key(str(t))
    (t / "bootstrap" / "hs-hosted-x86_64").write_bytes(b"seed-v2")
    differs("jit key changes when the seed content changes", before, hs._jit_key(str(t)))

    # 3b. the seed changed without changing its mtime or size: a key built on
    # that pair cannot see this, and a checkout that preserves both serves a
    # driver built by a different seed
    seed = t / "bootstrap" / "hs-hosted-x86_64"
    before = hs._jit_key(str(t))
    st = os.stat(seed)
    seed.write_bytes(b"seed-v3")
    os.utime(seed, ns=(st.st_atime_ns, st.st_mtime_ns))
    check("seed still looks unchanged to stat", (os.stat(seed).st_size, os.stat(seed).st_mtime_ns),
          (st.st_size, st.st_mtime_ns))
    differs("jit key changes when the seed changes under a fixed mtime", before, hs._jit_key(str(t)))

    # 4. an unrelated file must not change either key, or reuse dies
    before_cc, before_jit = hs._cc_key(str(t)), hs._jit_key(str(t))
    (t / "docs" / "testing.md").write_text("# testing, edited\n")
    check("cc key ignores an unrelated file", hs._cc_key(str(t)), before_cc)
    check("jit key ignores an unrelated file", hs._jit_key(str(t)), before_jit)

    # 5. a missing input is a refusal, not a guess: no cache path, and the
    # caller builds uncached instead of reusing something it cannot vouch for
    (t / "interp.py").unlink()
    check("cc key refuses a missing compiler input", hs._cc_key(str(t)), None)
    check("cc cache path refuses", hs._cc_cache_path(str(t)), None)
    (t / "bootstrap" / "hs-hosted-x86_64").unlink()
    check("jit key refuses a missing seed", hs._jit_key(str(t)), None)
    check("jit cache path refuses", hs._jit_cache_path(str(t)), None)

print("%d/%d cache key gates" % (total - fails, total))
sys.exit(1 if fails else 0)
