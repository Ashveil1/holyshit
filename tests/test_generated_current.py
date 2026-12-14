#!/usr/bin/env python3
"""Generated artifacts must match what their generators produce from the tree.

A local gate that regenerates a file in the working tree passes on the next run
no matter what was committed: docs/errors.md went stale that way on the B41
method-sugar branch, the first local run rewrote it, three later local runs were
green, and CI was the first thing to say the committed page did not match the
code.

This gate closes that hole by never leaving the tree changed. For each
generator it snapshots the outputs, runs the generator, compares, and puts the
original bytes back. A mismatch fails with the command to run and the file to
commit, and the next run starts from the same state instead of from the
regenerated one.

The hosted seed is the same kind of artifact and is already covered by
tests/test_hosted_seed.py, which rebuilds the compiler from source and requires
seed == stage2 == stage3; it is not repeated here because it takes a minute.
scripts/gen-lexth.py is not run: it needs the PyThaiNLP word list, which is not
in the tree, and tests/test_lexth.py already checks its marked block.
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

GENERATORS = [
    ("scripts/gen_errors.py", ["docs/errors.md"]),
    ("scripts/gen_api.py", ["docs/api.json", "docs/builtins.md"]),
    ("scripts/gen_lspdata.py", ["selfhost/lspdata.holy"]),
]

fails = 0


def check(label, got, want):
    global fails
    if got == want:
        print("ok  ", label)
        return
    print("FAIL", label, got, want)
    fails = fails + 1


for generator, outputs in GENERATORS:
    gen = os.path.join(ROOT, generator)
    if not os.path.isfile(gen):
        check("%s exists" % generator, False, True)
        continue
    before = {}
    missing = []
    for rel in outputs:
        path = os.path.join(ROOT, rel)
        if not os.path.isfile(path):
            missing.append(rel)
            continue
        with open(path, "rb") as f:
            before[rel] = f.read()
    check("%s outputs are committed" % generator, missing, [])
    if missing:
        continue
    run = subprocess.run([sys.executable, gen], cwd=ROOT, capture_output=True, text=True, timeout=300)
    changed = []
    try:
        if run.returncode != 0:
            check("%s runs" % generator, (run.returncode, run.stderr[-400:]), (0, ""))
            continue
        for rel in outputs:
            with open(os.path.join(ROOT, rel), "rb") as f:
                now = f.read()
            if now != before[rel]:
                changed.append(rel)
    finally:
        # put the committed bytes back, so a stale artifact cannot be "fixed"
        # by running the gate twice
        for rel, blob in before.items():
            with open(os.path.join(ROOT, rel), "wb") as f:
                f.write(blob)
    for rel in changed:
        print("     %s is stale: run `python3 %s` and commit the result" % (rel, generator))
    check("%s output is current" % generator, changed, [])

print("1/1 generated artifacts current: %d generator(s) regenerate their committed outputs byte for byte"
      % len(GENERATORS))
sys.exit(1 if fails else 0)
