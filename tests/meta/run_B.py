#!/usr/bin/env python3
"""Audit B runner (spec B v1). AI-authored, not human-validated.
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
    for l in open(os.path.join(HERE, 'seeds_B.txt'), encoding='utf8'):
        if l.startswith('#') or not l.strip(): continue
        lang, s, neg, cat = [x.strip() for x in l.rstrip('\n').split('|')]
        S.append({'lang': lang, 'text': s, 'cls': neg, 'cat': cat})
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


def main():
    S = seeds(); res = {'binary_sha256': hashlib.sha256(open(BIN, 'rb').read()).hexdigest(), 'seeds': []}
    COP = ('เป็น', 'คือ')
    for s in S:
        t = s['text']; ms = {'base': t, 'P_krub': t + 'ครับ' if s['lang'] == 'th' else None, 'W_both3': '   ' + t + '   '}
        if s['lang'] == 'th':
            m = [x for x in re.finditer('เป็น', t)]
            if m: ms['Z_after_cop'] = t[:m[-1].end()] + ZW + t[m[-1].end():]
        d = {'seed': s, 'runs': {}}
        for name, inp in ms.items():
            if inp is None: continue
            a, b = readings(inp), readings(inp)
            t0 = (a['rc'] != 0 or a['timeout'] or a['bad_lines'] or a['raw'] != b['raw'])
            tr = a['triples']
            flags = []
            if s['cls'] == 'y' and any(x[3] == 'pos' for x in tr): flags.append('I1_positive_for_negated')
            if s['cls'] == 'n' and any(x[3] == 'neg' for x in tr): flags.append('I2_negative_for_plain')
            if any(not s1_ok(x, inp) for x in tr): flags.append('S1_span')
            if t0: flags.append('T0')
            d['runs'][name] = {'inp': inp, 'triples': tr, 'flags': flags}
        res['seeds'].append(d)
    json.dump(res, open(OUT, 'w'), ensure_ascii=False, indent=1)
    n = sum(1 for d in res['seeds'] for r in d['runs'].values() for f in r['flags'])
    print('seeds', len(S), 'flags', n)
main()
