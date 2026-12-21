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

    # 6. end to end, because "the key changes" is not the same claim as "the
    # compiler did not serve the binary it built before". Two real builds of a
    # real tree, with a selfhost module removed between them: the second must
    # produce a different cache entry and a working compiler, not a stale hit.
    # A removed module is a different key rather than a refusal, because the
    # module set is discovered; the refusal covers the inputs whose names are
    # fixed - the eight compiler sources and the seed - and those are the two
    # cases above.
    real = Path(d) / "tree"
    for rel in COMPILER:
        (real / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, real / rel)
    shutil.copytree(ROOT / "selfhost", real / "selfhost")
    shutil.copytree(ROOT / "std", real / "std")
    cache = Path(d) / "cc-cache"
    prog = Path(d) / "hello.holy"
    prog.write_text('print "cache-refusal-ok"\n')
    out = Path(d) / "hello.bin"
    env = dict(os.environ, HS_CC_CACHE=str(cache), HSPATH=str(real))

    def cc():
        return subprocess.run([sys.executable, str(real / "hs.py"), "cc",
                               str(prog), "-o", str(out)],
                              capture_output=True, text=True, env=env, timeout=300)

    first = cc()
    check("cc builds with the whole tree", first.returncode, 0)
    before = sorted(os.listdir(cache)) if cache.is_dir() else []
    check("the first build cached one compiler", len(before), 1)

    (real / "selfhost" / "be" / "jit_run.holy").unlink()
    second = cc()
    check("cc still builds with a module removed", second.returncode, 0)
    after = sorted(os.listdir(cache)) if cache.is_dir() else []
    check("the removed module did not reuse the old compiler",
          sorted(set(after) - set(before)) != [], True)
    run = subprocess.run([str(out)], capture_output=True, text=True, timeout=60)
    check("the compiler built after the removal runs", run.stdout.strip(),
          "cache-refusal-ok")

    # 7. the refusal end to end. A tree with one listed compiler input gone has
    # no key at all, so the compiler builds into a temp directory - not into the
    # checkout - and stores nothing. iropt.py is the one listed input `hs cc`
    # does not need to run, which is what makes this reachable.
    nokey = Path(d) / "nokey"
    for rel in COMPILER:
        if rel == "iropt.py":
            continue
        (nokey / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, nokey / rel)
    shutil.copytree(ROOT / "selfhost", nokey / "selfhost")
    shutil.copytree(ROOT / "std", nokey / "std")
    check("a missing listed input means no key", hs._cc_key(str(nokey)), None)
    nk_cache = Path(d) / "nokey-cache"
    nk_out = Path(d) / "nokey.bin"
    nk_env = dict(os.environ, HS_CC_CACHE=str(nk_cache), HSPATH=str(nokey))
    r = subprocess.run([sys.executable, str(nokey / "hs.py"), "cc", str(prog),
                        "-o", str(nk_out)],
                       capture_output=True, text=True, env=nk_env, timeout=300)
    check("cc still compiles with no key", r.returncode, 0)
    check("nothing was cached under a refused key",
          sorted(os.listdir(nk_cache)) if nk_cache.is_dir() else [], [])
    # The old path wrote selfhost/.cc-uncached.<pid>, so this has to walk the
    # tree: a check of the top level alone passes over the file it is looking for.
    check("nothing was left behind in the checkout",
          [str(p.relative_to(nokey)) for p in nokey.rglob(".cc-uncached*")], [])
    nk_run = subprocess.run([str(nk_out)], capture_output=True, text=True,
                            timeout=60)
    check("the compiler built with no key runs", nk_run.stdout.strip(),
          "cache-refusal-ok")

print("%d/%d cache key gates" % (total - fails, total))
sys.exit(1 if fails else 0)
