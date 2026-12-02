#!/usr/bin/env python3
"""L2 runner: feed cached Wikipedia text to the native agent via 'read corpus', ask the frozen questions, score.
AI-authored / not human-validated. Usage: l2-run.py --binary BIN [--out FILE] [--split heldout|dev|all]"""
import argparse, json, os, subprocess, tempfile, re
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
ap = argparse.ArgumentParser(); ap.add_argument('--binary', required=True); ap.add_argument('--out'); ap.add_argument('--split', default='all'); ap.add_argument('--reader', action='store_true'); ap.add_argument('--set', default='v1')
a = ap.parse_args()
import hashlib
SETS = {'v1': (['articles'], 'questions-v1'), 'v2': (['articles-v2'], 'questions-v2'), 'v3': (['articles-v3'], 'questions-v3'),
        'devnt': (['articles', 'articles-v2'], 'questions-dev-notitle')}
mans, qf = SETS[a.set]
arts = {}
for f in mans:
    for x in json.load(open(ROOT/('tests/l2/%s.json' % f)))['articles']: arts[x['title']] = x
Q = json.load(open(ROOT/('tests/l2/%s.json' % qf)))['items']
def cached(t):
    x = arts[t]; k = hashlib.sha256((x['lang']+':'+t).encode()).hexdigest()[:16]
    return json.load(open(ROOT/'tests/l2/cache'/(k+'.json')))
lines = []
for t in arts:
    r = cached(t); body = ' /// '.join(' '.join(p.split()) for p in r['text'].split('\n') if p.strip())
    lines.append(('read article %s %s %s %s: %s' % (arts[t]['lang'], r['revid'], 'wiki-'+arts[t]['lang']+'-a'+hashlib.sha256(t.encode()).hexdigest()[:6], t, body)) if a.reader else ('read corpus wiki-%s-%s: %s' % (arts[t]['lang'], 'a'+hashlib.sha256(t.encode()).hexdigest()[:6], body)))
qs = [q for q in Q if a.split == 'all' or q['split'] == a.split]
for q in qs: lines.append(q['q'])
env = dict(os.environ)
with tempfile.TemporaryDirectory() as d:
    p = subprocess.run([os.path.abspath(a.binary)], input='\n'.join(lines)+'\nquit\n', capture_output=True, text=True, cwd=d, env=env, timeout=600)
outs = p.stdout.split('\n')
# replies: last len(qs) non-empty lines before exit
body = outs[1:]  # skip banner; one reply line per input line
rep = body[len(arts):len(arts)+len(qs)]
res = []; c = w = ab = ok_abs = 0
ABST = ('ไม่รู้จัก','i do not understand','ไม่เข้าใจ','do not have','ไม่ทราบ','ไม่มีข้อมูล','ไม่แน่ใจ',"don't know","do not know",'no information','not stated','ไม่พบ')
for q, r in zip(qs, rep):
    abst = any(m in r for m in ABST)
    if 'จำไว้แล้ว' in r or r.startswith('noted') or r.startswith('ok, i'): res.append({'id': q['id'], 'split': q['split'], 'q': q['q'], 'reply': r, 'status': 'MIS-TAUGHT'}); continue
    if q['gold'] is None:
        s = 'abstain-ok' if abst else 'WRONG'
    else:
        rb = r.split(', rev ',1)[-1].split(': ',1)[-1] if ', rev ' in r else r
        if q['gold'] in rb and ('wiki' in r.lower() or 'Wikipedia' in r): s = 'correct'
        elif q['gold'] in rb: s = 'correct-no-source'
        elif abst or r.strip()=='' : s = 'abstain-miss'
        else: s = 'WRONG'
    res.append({'id': q['id'], 'split': q['split'], 'q': q['q'], 'reply': r, 'status': s})
from collections import Counter
for sp in ('heldout','dev','heldout2','heldout3','devnt'):
    cn = Counter(x['status'] for x in res if x['split']==sp)
    print(sp, dict(cn), 'n=', sum(cn.values()))
if a.out: json.dump(res, open(a.out,'w'), ensure_ascii=False, indent=1)
for x in res[:60]: print(x['status'].ljust(18), x['q'][:40], '=>', x['reply'][:90])
