#!/usr/bin/env python3
"""Cache keys, end to end: two real builds of a real tree (B65).

The key functions are asserted in tests/test_cache_keys.py, which is portable.
This is the other half, and it needs a host that can execute an x86-64 ELF: it
builds the self-hosted compiler with `hs.py cc` and then runs the compiler it
built. Off x86-64 it is skipped by name in tests/run_all.py (HOST_X86_ONLY),
which keeps the portable half running everywhere instead of losing the whole
file to the host - the reason is the suite's, not the file's.

What it pins: a removed selfhost module must produce a different cache entry and
a working compiler rather than a stale hit, and a tree with one listed compiler
input gone must have no key at all - building into a temp directory, storing
nothing, and leaving nothing behind in the checkout.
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


with tempfile.TemporaryDirectory(prefix="cachekeys-build-") as d:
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
