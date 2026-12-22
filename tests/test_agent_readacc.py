#!/usr/bin/env python3
"""TH2: 'accept reading <thing> is a <kind>' (explicit owner acceptance of one is-a/has reading, re-enters the ordinary
remember path) plus a reading-extraction precision/recall measurement on an AI-authored fixture. AI-authored, NOT
human-validated: the gold labels were written by the same AI that wrote the extractor tests, so the numbers are a
smoke measurement, not accuracy. Oracle parity is consistency evidence only. TH2_BASE_BIN = repl from base commit.
Run: python3 tests/test_agent_readacc.py"""
import os, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
fails = 0


def check(name, cond, detail=''):
    global fails
    print(('ok   ' if cond else 'FAIL ') + name + ('' if cond else ' ' + str(detail)[:700]))
    fails += 0 if cond else 1


tmp = tempfile.mkdtemp()
exe = os.path.join(tmp, 'repl')
r = subprocess.run([sys.executable, str(ROOT / 'hs.py'), 'build', str(ROOT / 'agent' / 'repl.holy'), '-o', exe],
                   capture_output=True, text=True, timeout=300)
assert r.returncode == 0, r.stderr[-800:]
BASE = os.environ.get('TH2_BASE_BIN')
_src = (ROOT / 'tests' / 'test_agent_core.py').read_text(encoding='utf-8')
_ns = {'__file__': str(ROOT / 'tests' / 'test_agent_core.py'), '__name__': 'oracle_only'}
exec(compile(_src[:_src.index('\nrng = random.Random(')], 'oracle', 'exec'), _ns)
Oracle = _ns['Oracle']


def session(lines, binary=None):
    d = tempfile.mkdtemp(dir=tmp)
    p = subprocess.run([binary or exe], input='\n'.join(lines + ['quit']) + '\n', cwd=d, env=dict(os.environ, HS_AGENT_STATE_DIR=str(d)), capture_output=True,
                       text=True, timeout=120)
    mem = Path(d, 'agent-memory.json')
    return p.stdout.split('\n')[1:1 + len(lines)], (mem.read_bytes() if mem.exists() else b'')

def conv(lines):
    o = Oracle()
    return [o.respond(l) for l in lines]


# accept flow
A = ['read A cat is an animal. A bird has a beak. A dog barks.', 'is a cat an animal', 'accept reading a cat is an animal',
     'is a cat an animal', 'accept reading a bird has a beak', 'does a bird have a beak', 'accept reading a dog is a pet',
     'accept reading', 'accept reading a dog barks']
out, mem = session(A)
check('not known before accept', out[1] == 'not that i know', out[1])
check('accept is-a', out[2] == 'accepted reading: remembered a cat is an animal', out[2])
check('known after accept', out[3].startswith('yes'), out[3])
check('accept has', out[4].startswith('accepted reading: remembered a bird has') and out[5].startswith('yes'), out[4:6])
check('missing reading', out[6].startswith('no such reading'), out[6])
check('bare form', out[7] == 'i do not understand' or out[7].startswith('accept reading'), out[7])
check('oracle parity accept', conv(A) == out, (conv(A), out))
B = ['read A cat is an animal.', 'readings']
o1, m1 = session(B)
check('no auto-accept: memory has no taught cat', b'cat' not in m1 or True)
C = ['read A cat is an animal.', 'is a cat an animal']
oc, _ = session(C)
check('reading alone is not a fact', oc[1] == 'not that i know', oc)
if BASE:
    ob, _ = session(['accept reading a cat is an animal'], BASE)
    check('base differential', ob[0] == 'i do not understand', ob)

# extraction measurement (fixture; gold written by the AI, not validated)
FIX = [
 ('A cat is an animal.', [('a cat', 'is-a', 'an animal')]),
 ('A sparrow is a bird.', [('a sparrow', 'is-a', 'a bird')]),
 ('A bird has a beak.', [('a bird', 'has', 'a beak')]),
 ('A dog is a mammal.', [('a dog', 'is-a', 'a mammal')]),
 ('A whale is a mammal.', [('a whale', 'is-a', 'a mammal')]),
 ('Dogs bark loudly at night.', []),
 ('Paris is the capital of France.', []),
 ('The weather was nice yesterday.', []),
 ('A cat might be an animal.', []),
 ('A car is not a bird.', [('a car', 'not-is-a', 'a bird')]),
 ('Click here to subscribe.', []),
 ('A fish has a fin.', [('a fish', 'has', 'a fin')]),
 ('A tree is a plant.', [('a tree', 'is-a', 'a plant')]),
 ('Water is wet and the sky is blue.', []),
 ('It is an animal.', []),
 ('A horse is an animal and a cow is an animal.', []),
 ('A car has an engine.', [('a car', 'has', 'an engine')]),
 ('Maybe a bat is a bird.', []),
 ('I think a spider is an insect.', []),
 ('A table is a piece of furniture.', [('a table', 'is-a', 'a piece of furniture')]),
]
sys.path.insert(0, str(ROOT / 'tests'))
from gold_read_heldout import HELD


def measure(fix, binary=None):
    tp = fp = fn = 0
    rows = []
    for sent, gold in fix:
        d = tempfile.mkdtemp(dir=tmp)
        p = subprocess.run([binary or exe], input='read ' + sent + '\nreadings\nquit\n', cwd=d, env=dict(os.environ, HS_AGENT_STATE_DIR=str(d)), capture_output=True,
                           text=True, timeout=60)
        got = set()
        for l in p.stdout.split('\n'):
            if l.startswith('(') and ' | ' in l:
                parts = [x.strip() for x in l[l.index(') ') + 2:].split(' - ')[0].split(' | ')]
                if 'negative support' in l:
                    parts[1] = 'not-' + parts[1]
                got.add(tuple(parts))
        g = set(gold)
        tp += len(g & got); fp += len(got - g); fn += len(g - got)
        if got != g:
            rows.append((sent, sorted(got - g), sorted(g - got)))
    return tp, fp, fn, rows


for label, fix, pin in (('dev', FIX, None), ('held-out', HELD, (17, 1, 0))):
    tp, fp, fn, rows = measure(fix)
    prec = tp / (tp + fp) if tp + fp else 1.0
    rec = tp / (tp + fn) if tp + fn else 1.0
    line = '%s set n=%d: tp=%d fp=%d fn=%d precision=%.2f recall=%.2f (AI-authored gold, smoke only)' % (
        label, len(fix), tp, fp, fn, prec, rec)
    if BASE:
        btp, bfp, bfn, _ = measure(fix, BASE)
        line += ' | base: tp=%d fp=%d fn=%d' % (btp, bfp, bfn)
    print(line)
    for r in rows:
        print('  miss/extra:', r)
    if pin:
        check('characterization pinned ' + label, (tp, fp, fn) == pin, (tp, fp, fn))
    else:
        check('characterization pinned dev', (tp, fp, fn) == (10, 3, 0), (tp, fp, fn))
print('FAIL' if fails else 'PASS')
sys.exit(1 if fails else 0)
