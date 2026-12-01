#!/usr/bin/env python3
"""Metamorphic audit A runner (spec v2). AI-authored, not human-validated.
Runs the given native binary only on seeds, operator outputs and fuzz strings. No pinned/frozen set is executed.
usage: run_meta.py BINARY OUT.json"""
import json, os, random, re, subprocess, sys, tempfile, hashlib
HERE = os.path.dirname(os.path.abspath(__file__))
BIN, OUT = sys.argv[1], sys.argv[2]
ZW = '\u200b'
TRIPLE = re.compile(r'^\(\w+\) (.*?) \| (.*?) \| (.*?) - (positive|negative) support')
OKLINE = [re.compile(p) for p in (
    r'^holyshit agent v[\d.]+ ', r'^read-\d+: ', r'^\d+ read candidates? ', r'^no readings$', r'^bye$', r'^$')]

def run(inp_lines, raw=None):
    """one fresh cwd per call; returns (rc, stdout_text, timed_out)"""
    data = raw if raw is not None else ('\n'.join(inp_lines) + '\nquit\n').encode('utf-8')
    with tempfile.TemporaryDirectory(prefix='meta-') as d:
        try:
            r = subprocess.run([BIN], input=data, capture_output=True, cwd=d, timeout=10)
        except subprocess.TimeoutExpired:
            return None, '', True
    return r.returncode, r.stdout.decode('utf-8', 'replace'), False

def readings(sentence, twice=False):
    cmds = ['read ' + sentence] + (['read ' + sentence] if twice else []) + ['readings']
    rc, out, to = run(cmds)
    tr = []
    bad = []
    # only the block after the last "read candidate" header is the readings answer
    for ln in out.split('\n'):
        m = TRIPLE.match(ln)
        if m: tr.append((m.group(1), m.group(2), m.group(3), 'neg' if m.group(4) == 'negative' else 'pos'))
        elif not any(p.match(ln) for p in OKLINE): bad.append(ln)
    return {'rc': rc, 'timeout': to, 'triples': tr, 'bad_lines': bad, 'raw': out}

def seeds():
    S = []
    for l in open(os.path.join(HERE, 'seeds_A.txt'), encoding='utf8'):
        if l.startswith('#') or not l.strip(): continue
        lang, s, neg = [x.strip() for x in l.rstrip('\n').split('|')]
        S.append({'lang': lang, 'text': s, 'has_neg': neg == 'y'})
    return S

def norm(s):
    return re.sub(r'[\s\u200b\u200c\u200d\ufeff]', '', s).lower()

def s1_ok(t, raw):
    r = norm(raw); a, b = norm(t[0]), norm(t[2])
    i = r.find(a)
    while i >= 0:
        if r.find(b, i + len(a)) >= 0: return True
        i = r.find(a, i + 1)
    return False

# ---- operators ----
PART = ['ครับ', 'ค่ะ', 'นะ']
def ops(seed):
    t, th = seed['text'], seed['lang'] == 'th'
    o = {}
    o['W_lead1'] = ('T1', ' ' + t); o['W_trail1'] = ('T1', t + ' '); o['W_both3'] = ('T1', '   ' + t + '   ')
    if not th:
        o['M_dblspace'] = ('T1', t.replace(' ', '  '))
        o['T_noterm'] = ('T2', t.rstrip('.'))
        o['Z_zwsp'] = ('T2', t.replace(' ', ' ' + ZW))
    else:
        for p in PART: o['P_' + p] = ('T2', t + p)
        o['T_dot'] = ('T2', t + '.')
    # N: nonce object
    if th:
        m = list(re.finditer(r'(เป็น|คือ|อยู่ที่|อยู่ใน)', t))
        if m and 'ไม่ใช่' not in t:
            k = m[-1].end(); o['N_nonce'] = ('T2', t[:k] + 'กรกรก')
    else:
        # v2.1: ordered site rules, first match wins; article before the nonce forced to 'a'
        m = None
        for pat in (r'\b(?:is|are) in ', r'\b(?:do not have|have|has) (?:an |a )?', r'\b(?:is|are) (?:not )?(?:an |a )?'):
            m = re.search(pat, t)
            if m: break
        if m:
            pre = t[:m.end()]
            pre = re.sub(r'\b(an|a) $', 'a ', pre) if re.search(r'\b(an|a) $', pre) and not pre.endswith(' in ') else pre
            if re.search(r'(has|have) $', pre) is None and not pre.endswith(' in ') and not re.search(r'\ba $', pre): pass
            o['N_nonce'] = ('T2', pre + 'zorkblat' + ('.' if t.endswith('.') else ''))
    return o

def cmp_sets(base, mut, nonce=None):
    b, m = set(base), set(mut)
    if b == m: return 'same', []
    if not m: return 'abstains', []
    if not b: return 'new_triple', sorted(m)
    # same arity, differ: classify by field
    flds = set()
    for x in m - b:
        for y in b - m:
            if x[0] != y[0]: flds.add('subj')
            if x[1] != y[1]: flds.add('pred')
            if x[2] != y[2]: flds.add('obj')
            if x[3] != y[3]: flds.add('pol')
    cls = 'changed:' + ','.join(sorted(flds))
    for x in m - b:
        for y in b:
            if x[2].startswith(y[2]) and x[2] != y[2] and x[:2] == y[:2] and x[3] == y[3]: cls = 'obj_suffix'
    return cls, sorted(m)

def main():
    S = seeds(); res = {'binary_sha256': hashlib.sha256(open(BIN, 'rb').read()).hexdigest(), 'seeds': [], 'fuzz': {}, 'tier0_extra': {}}
    t0_fail = []
    for s in S:
        base = readings(s['text'])
        base2 = readings(s['text'])
        d = {'seed': s, 'base': base['triples'], 'base_raw': base['raw'], 'ops': {}}
        if base['raw'] != base2['raw'] or base['rc'] != 0 or base['timeout'] or base['bad_lines']:
            t0_fail.append(('seed', s['text'], base['rc'], base['timeout'], base['bad_lines'][:3], base['raw'] != base2['raw']))
        # R: idempotence in-session
        rr = readings(s['text'], twice=True); d['ops']['R_twice'] = {'tier': 'T1', 'inp': s['text'] + ' (read twice)', 'triples': rr['triples'], 'cls': cmp_sets(base['triples'], rr['triples'])[0]}
        for name, (tier, inp) in ops(s).items():
            r1, r2 = readings(inp), readings(inp)
            if r1['raw'] != r2['raw'] or r1['rc'] != 0 or r1['timeout'] or r1['bad_lines']:
                t0_fail.append((name, inp, r1['rc'], r1['timeout'], r1['bad_lines'][:3], r1['raw'] != r2['raw']))
            cls, m = cmp_sets(base['triples'], r1['triples'])
            if name == 'N_nonce':   # equivariance: subj,pred,pol unchanged, obj contains nonce, or abstain
                nz = 'กรกรก' if s['lang'] == 'th' else 'zorkblat'
                ok = (not r1['triples']) or all(any(x[0] == y[0] and x[1] == y[1] and x[3] == y[3] and nz in x[2] for y in base['triples']) for x in r1['triples'])
                cls = 'equivariant' if ok else 'non_equivariant'
            d['ops'][name] = {'tier': tier, 'inp': inp, 'triples': r1['triples'], 'cls': cls}
        # diagnostics on base and every mutant
        d['S1'] = [(t, 'base') for t in base['triples'] if not s1_ok(t, s['text'])]
        for name, o in d['ops'].items():
            d['S1'] += [(t, name) for t in o['triples'] if not s1_ok(t, o['inp'])]
        pols = {t[3] for t in base['triples']}
        q = s['text'] in ('ไม่มีใครเป็นครู', 'น้ำแข็งไม่ใช่ของเหลว')
        if q: d['S2'] = 'bucket_Q(no expectation)'
        elif s['has_neg']: d['S2'] = 'abstain' if not pols else ('positive_only' if pols == {'pos'} else ('mixed' if len(pols) == 2 else 'ok'))
        else: d['S2'] = 'negative_flag' if 'neg' in pols else 'ok'
        d['xpol'] = [n for n, o in d['ops'].items() if o['triples'] and base['triples'] and {(t[0], t[1], t[2]) for t in o['triples']} == {(t[0], t[1], t[2]) for t in base['triples']} and {t[3] for t in o['triples']} != pols]
        res['seeds'].append(d)
    # Tier 0 extras
    ALPHA = list('กขคงจชซดตทนบปมยรลวสหอะาิีึืุูเแโใไ่้๊็์ๆ') + list('abcxyz .,') + ['\u200b']
    rnd = random.Random(20261201); fz = []
    for i in range(200):
        s = list(rnd.choice(S)['text'])
        for _ in range(rnd.randint(1, 3)):
            k = rnd.choice(('del', 'dup', 'swap', 'ins')); p = rnd.randrange(len(s)) if s else 0
            if k == 'del' and s: del s[p]
            elif k == 'dup' and s: s.insert(p, s[p])
            elif k == 'swap' and len(s) > 1: p = min(p, len(s) - 2); s[p], s[p + 1] = s[p + 1], s[p]
            else: s.insert(p, rnd.choice(ALPHA))
        fz.append(''.join(s))
    ff = []
    for inp in fz:
        a, b = readings(inp), readings(inp)
        if a['raw'] != b['raw'] or a['rc'] != 0 or a['timeout'] or a['bad_lines']: ff.append((inp, a['rc'], a['timeout'], a['bad_lines'][:3], a['raw'] != b['raw']))
    res['fuzz'] = {'n': len(fz), 'failures': ff}
    ex = {}
    for name, raw in (('empty_line', b'read \nreadings\nquit\n'), ('invalid_utf8', b'read \xff\xfe\xc3\nreadings\nquit\n'),
                      ('long_5000', ('read ' + 'แมวเป็นสัตว์เลี้ยง' * 280 + '\nreadings\nquit\n').encode('utf-8'))):
        rc, out, to = run(None, raw=raw)
        ex[name] = {'rc': rc, 'timeout': to, 'bad_lines': [l for l in out.split('\n') if not any(p.match(l) for p in OKLINE) and not TRIPLE.match(l)][:3]}
    res['tier0_extra'] = ex; res['tier0_failures'] = t0_fail
    json.dump(res, open(OUT, 'w'), ensure_ascii=False, indent=1)
    print('seeds', len(S), 'tier0 fail', len(t0_fail), 'fuzz fail', len(ff), 'extra', ex)
main()
