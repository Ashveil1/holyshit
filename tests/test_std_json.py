#!/usr/bin/env python3
"""std.json.load_or against Python's own reading of the same files.

Every case is a real file on disk: the function's whole subject is what it does
when the file is missing, damaged, the wrong shape, or carries more than the
caller knows about. Runs on the reference interpreter and the shipped seed.
"""
import json, os, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV = dict(os.environ, HSROOT=str(ROOT), HSPATH=os.pathsep.join([
    str(ROOT), str(ROOT / 'selfhost'), str(ROOT / 'selfhost/be')]))

FRESH = {"items": [], "count": 0}

def valid(v):
    return isinstance(v, dict) and "items" in v and "count" in v

CASES = []
def case(name, text, want, validator="valid"):
    CASES.append((name, text, want, validator))

# absent
case("absent", None, FRESH)
# not JSON at all
case("not-json", "{not json", FRESH)
# JSON of the wrong shape
case("wrong-shape", json.dumps({"items": []}), FRESH)
# JSON whose top level is not an object
case("not-an-object", json.dumps([1, 2]), FRESH)
# valid, ordinary
case("valid", json.dumps({"items": ["a"], "count": 1}), {"items": ["a"], "count": 1})
# valid, with a key the caller never mentions: it must survive
case("unknown-key", json.dumps({"items": [], "count": 0, "future": {"x": 1}}),
     {"items": [], "count": 0, "future": {"x": 1}})
# parses and validates, but a known key is explicitly null: null must survive
case("explicit-null", json.dumps({"items": None, "count": 0}),
     {"items": None, "count": 0})
# parses and validates, but a known key is explicitly empty: empty must survive
case("explicit-empty", json.dumps({"items": [], "count": 0}),
     {"items": [], "count": 0})
case("explicit-empty-string", json.dumps({"items": "", "count": 0}),
     {"items": "", "count": 0})
case("explicit-zero", json.dumps({"items": [], "count": 0}),
     {"items": [], "count": 0})
# no validator: any parse is accepted
case("no-validator", json.dumps({"anything": 1}), {"anything": 1}, validator="null")
# a validator that raises is a rejection, not a crash
case("validator-raises", json.dumps({"items": [], "count": 0}), FRESH,
     validator="boom")

def build(dirpath):
    lines = ["import std.json", "import std.str", ""]
    lines.append('def valid(v):')
    lines.append('  if not has(v, "items"):')
    lines.append('    return false')
    lines.append('  return has(v, "count")')
    lines.append('def boom(v):')
    lines.append('  raise "validator blew up"')
    lines.append('fresh = {"items": [], "count": 0}')
    for i, (name, text, want, validator) in enumerate(CASES):
        p = os.path.join(dirpath, "case%d.json" % i)
        if text is not None:
            with open(p, "w", encoding="utf-8") as f:
                f.write(text)
        v = {"valid": "valid", "null": "null", "boom": "boom"}[validator]
        lines.append('print json_str(std.json.load_or("%s", fresh, %s))' % (p, v))
    prog = os.path.join(dirpath, "cases.holy")
    with open(prog, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return prog

def run(argv):
    r = subprocess.run(argv, capture_output=True, text=True, env=ENV)
    if r.returncode != 0:
        return None, r.stderr.strip()[:400]
    return [l for l in r.stdout.split("\n") if l != ""], ""

fails = 0
total = 0
with tempfile.TemporaryDirectory(prefix="stdjson-") as d:
    prog = build(d)
    want = [json.dumps(w, sort_keys=True) for _, _, w, _ in CASES]
    routes = [("interp", [sys.executable, str(ROOT / "interp.py"), prog]),
              ("native", [str(ROOT / "bootstrap" / "hs-hosted-x86_64"), prog, os.path.join(d, "out")])]
    for label, argv in routes:
        got, err = run(argv)
        if got is None:
            print("FAIL %s: %s" % (label, err)); fails += 1; total += 1; continue
        if label == "native":
            got, err = run([os.path.join(d, "out")])
            if got is None:
                print("FAIL %s run: %s" % (label, err)); fails += 1; total += 1; continue
        for (name, _, _, _), w, g in zip(CASES, want, got):
            total += 1
            # compare as JSON values, not text: key order is not the subject
            try:
                ok = json.loads(g) == json.loads(w)
            except Exception:
                ok = False
            if not ok:
                print("FAIL %s %s: got %s want %s" % (label, name, g, w))
                fails += 1
print("%d/%d std.json gates" % (total - fails, total))
sys.exit(1 if fails else 0)
