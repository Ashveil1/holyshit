#!/usr/bin/env python3
"""L0 measurement harness: the baseline report card that precedes any L1 work.

Three SEPARATE tracks, never blended into one score:
  1 mechanics    sentence->triple extraction P/R/F1 (tests/reader_eval.txt is
                 IN-SAMPLE: the A17 patterns were built against it; the
                 held-out set tests/l0/mechanics-heldout-v1.txt is the number
                 that counts)
  2 understanding  the frozen Thai eval replies: parse rate (not "ไม่เข้าใจ")
                 and wrong-class rate against the scored turn labels
  3 knowledge    held-out QA (tests/l0/knowledge-qa-v1.json): answer-correct /
                 wrong / honest-abstain / unparsed counts, dev vs held-out split
Plus integrity checks: frozen-file hashes, doc-level split determinism,
held-out leakage (verbatim and named-entity) against dev/frozen/source files.

Runs on a REAL native binary (--binary). It never edits any corpus. All data
is AI-authored / not human-validated. Class-match on the understanding track
is a mechanical read of the reply opening, NOT a check that the reply content
is correct.

  python3 scripts/l0-report-card.py --binary /tmp/repl-w2 --replies \
      tests/selfeval/thai-core-ai-v1.replies-v006.json --out docs/agent/l0-report-card-v1
  python3 scripts/l0-report-card.py --pin     # (re)write tests/l0/l0-manifest.json
"""
import argparse, hashlib, json, os, re, subprocess, sys, tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LABEL = 'AI-authored / not human-validated'
FROZEN = ['tests/selfeval/thai-core-ai-v1/thai-core-ai-v1.corpus.json',
          'tests/selfeval/thai-core-ai-v1/thai-core-ai-v1.annotations.json',
          'tests/reader_eval.txt']
MECH = {'heldout-v1': 'tests/l0/mechanics-heldout-v1.txt', 'heldout-v2 (harder)': 'tests/l0/mechanics-heldout-v2.txt', 'v3 (post-L1.1 spec set)': 'tests/l0/mechanics-heldout-v3.txt'}
QA = {'v1': 'tests/l0/knowledge-qa-v1.json', 'v2 (harder)': 'tests/l0/knowledge-qa-v2.json', 'v3 (R8 targets, written after R8 frames existed)': 'tests/l0/knowledge-qa-v3.json'}
CORR = 'tests/l0/mechanics-corrected-gold-v1.txt'
PINNED = list(MECH.values()) + list(QA.values()) + [CORR]


def sha(p):
    return hashlib.sha256((ROOT / p).read_bytes()).hexdigest()


def run_session(binary, lines):
    """One fresh cwd per session (the repl persists agent-memory.json)."""
    with tempfile.TemporaryDirectory(prefix='l0-') as d:
        env = dict(os.environ)
        r = subprocess.run([binary], input='\n'.join(lines + ['quit']) + '\n',
                           capture_output=True, text=True, cwd=d, env=env,
                           timeout=60)
    out = r.stdout.split('\n')[1:]          # drop banner
    return out[:len(lines)]


# ---------------- track 1: mechanics ----------------
READ_RE = re.compile(r'^\(\w+\) (.*?) \| (.*?) \| (.*?) - (positive|negative) support')


def load_fixtures(path):
    for line in (ROOT / path).read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if line and not line.startswith('#'):
            yield [p.strip() for p in line.split('|')]


def mechanics(binary, path):
    tp = produced = expected = false_ex = 0
    per_lang = {}
    misses = []
    for parts in load_fixtures(path):
        lang, sent, kind = parts[0], parts[1], parts[2]
        # the repl prints the readings block as several lines; scan them all
        with tempfile.TemporaryDirectory(prefix='l0-') as d:
            r = subprocess.run([binary], input='read ' + sent + '\nreadings\nquit\n',
                               capture_output=True, text=True, cwd=d, timeout=60)
        got = set()
        for ln in r.stdout.split('\n'):
            m = READ_RE.match(ln)
            if m:
                got.add((m.group(1), m.group(2), m.group(3),
                         'pos' if m.group(4) == 'positive' else 'neg'))
        gold = set()
        if kind == 'extract':
            for g in ' | '.join(parts[2:]).split(' && '):
                gp = [x.strip() for x in g.split('|')]
                gold.add((gp[1], gp[2], gp[3], gp[4]))
        hit = gold & got
        pl = per_lang.setdefault(lang, Counter())
        pl['tp'] += len(hit)
        pl['produced'] += len(got)
        pl['expected'] += len(gold)
        tp += len(hit)
        produced += len(got)
        expected += len(gold)
        if kind != 'extract' and got:
            false_ex += 1
        if gold - got:
            misses.append([sent, sorted(gold - got)])

    def prf(t, p, e):
        pr = t / p if p else 1.0
        rc = t / e if e else 1.0
        f = 2 * pr * rc / (pr + rc) if pr + rc else 0.0
        return {'tp': t, 'produced': p, 'expected': e,
                'precision': round(pr, 3), 'recall': round(rc, 3), 'f1': round(f, 3)}
    res = prf(tp, produced, expected)
    res['false_extraction_fixtures'] = false_ex
    res['by_lang'] = {k: prf(v['tp'], v['produced'], v['expected'])
                      for k, v in sorted(per_lang.items())}
    res['misses'] = misses
    return res


# ---------------- track 2: understanding ----------------
UNPARSED = ('ไม่เข้าใจ', 'i do not understand')
ABSTAIN = ('ไม่รู้จัก', 'ไม่เคยถูกสอน', 'ไม่เคยเรียนรู้', 'i do not know', 'i never learned')
ACK = ('จำไว้แล้ว', 'เพิ่มไว้แล้ว', 'เข้าใจแล้ว', 'ลืมแล้ว', 'แก้ไว้แล้ว', 'ไม่เปลี่ยน',
       'ไม่มีอะไรให้ลืม', 'ไม่มีอะไรให้แก้')
CONTRA = ('ขัดกับที่สอนไว้',)
CLARIFY = ('หมายถึง',)
ANSWER = ('รู้',)       # "รู้ครับ ..." and "รู้อยู่แล้ว" (known-restate is an answer)


def reply_class(r):
    """Mechanical class of a reply from its opening: (epistemic, action)."""
    if r.startswith(UNPARSED):
        return ('unparsed', 'unparsed')
    if r.startswith(CONTRA):
        return ('contradicted', 'answer')
    if r.startswith(CLARIFY):
        return ('ambiguous', 'clarify')
    if r.startswith(ABSTAIN):
        return ('unknown', 'abstain')
    if r.startswith(ACK):
        return ('*', 'acknowledge')
    if r.startswith('รู้อยู่แล้ว'):
        return ('supported', 'acknowledge')
    if r.startswith(ANSWER):
        return ('supported', 'answer')
    return ('other', 'other')


def understanding(replies_path):
    corpus = json.loads((ROOT / FROZEN[0]).read_text(encoding='utf-8'))
    ann = json.loads((ROOT / FROZEN[1]).read_text(encoding='utf-8'))
    agreed = {d['item_id']: d.get('agreed_labels', {}) for d in ann['dispositions']
              if d['disposition'] == 'scored'}
    rep = json.loads((ROOT / replies_path).read_text(encoding='utf-8'))
    cat_of = {i['id']: i['category'] for i in corpus['items']}
    total = Counter()
    bycat = {}
    for it in rep['items']:
        cat = cat_of[it['id']]
        out = it['stdout'].split('\n')[1:]
        for st in it['scored_turns']:
            exp = tuple(agreed.get(it['id'], {}).get(str(st['turn']), st['expected']))
            r = out[st['turn'] - 1] if st['turn'] - 1 < len(out) else ''
            ep, ac = reply_class(r)
            c = bycat.setdefault(cat, Counter())
            c['turns'] += 1
            total['turns'] += 1
            if ep == 'unparsed':
                k = 'unparsed'
            elif ac == exp[1] and (ep == '*' or ep == exp[0]):
                k = 'class_match'
            elif exp[1] == 'answer' and ac == 'abstain':
                k = 'honest_abstain_miss'      # said "I do not know" when an answer existed
            elif exp[1] == 'abstain' and ac == 'answer':
                k = 'wrong_answer'              # answered when it should have abstained
            else:
                k = 'wrong_class'
            c[k] += 1
            total[k] += 1

    def rate(c):
        n = c['turns']
        parsed = n - c['unparsed']
        return {'turns': n, 'parse_rate': round(parsed / n, 3),
                'class_match': c['class_match'], 'unparsed': c['unparsed'],
                'honest_abstain_miss': c['honest_abstain_miss'],
                'wrong_answer': c['wrong_answer'], 'wrong_class': c['wrong_class'],
                'wrong_parse_rate': round((c['wrong_answer'] + c['wrong_class']) / n, 3)}
    return {'examinee_build': rep.get('examinee_build'),
            'corpus_sha256': rep.get('corpus_sha256'),
            'overall': rate(total),
            'by_category': {k: rate(v) for k, v in sorted(bycat.items())}}


# ---------------- track 3: knowledge ----------------
def knowledge(binary, path):
    data = json.loads((ROOT / path).read_text(encoding='utf-8'))
    res = {}
    detail = []
    for it in data['items']:
        qs = it['questions']
        lines = it['teach'] + [q['q'] for q in qs]
        out = run_session(binary, lines)
        for q, rep in zip(qs, out[len(it['teach']):]):
            ep, ac = reply_class(rep)
            if ep == 'unparsed':
                k = 'unparsed'
            elif q['gold'] is None:
                k = 'abstain_ok' if ac == 'abstain' else 'wrong'
            elif q['gold'] in rep and ac != 'abstain':
                k = 'answer_correct'
            elif ac == 'abstain':
                k = 'abstain_miss'
            else:
                k = 'wrong'
            res.setdefault(it['split'], Counter())[k] += 1
            detail.append([it['id'], it['split'], q['q'], rep, k])
    return {s: dict(c, n=sum(c.values())) for s, c in sorted(res.items())}, detail


# ---------------- integrity ----------------
def check_splits():
    items = []
    for p in QA.values():
        items += json.loads((ROOT / p).read_text(encoding='utf-8'))['items']
    data = {'items': items}
    bad = [i['id'] for i in data['items'] if i['split'] != (
        'heldout' if int(hashlib.sha256(i['id'].encode()).hexdigest(), 16) % 2 == 0 else 'dev')]
    return {'items': len(data['items']), 'split_mismatches': bad}


def entities(text):
    ents = set(re.findall(r'“([^”]+)”', text))
    for m in re.finditer(r'ชื่อ([^\s“”]{2,}?)(?=มี|อยู่|เป็น|$|\s)', text):
        ents.add(m.group(1))
    return ents


def leakage():
    held_lines = [' '.join(p[1:2]).strip().rstrip('.') for pth in MECH.values() for p in load_fixtures(pth)]
    qa = {'items': []}
    for pth in QA.values():
        qa['items'] += json.loads((ROOT / pth).read_text(encoding='utf-8'))['items']
    held_texts = [t for i in qa['items'] for t in i['teach'] + [q['q'] for q in i['questions']]]
    sources = {}
    for p in FROZEN[:1] + ['tests/reader_eval.txt', 'tests/test_agent_core.py']:
        sources[p] = (ROOT / p).read_text(encoding='utf-8')
    for p in sorted((ROOT / 'agent').glob('*.holy')):
        sources[str(p.relative_to(ROOT))] = p.read_text(encoding='utf-8')
    verbatim = []
    for t in held_lines + held_texts:
        for p, s in sources.items():
            if t and t in s:
                verbatim.append([t, p])
    ent_hits = []
    for i in qa['items']:
        for e in entities(' '.join(i['teach'])):
            for p, s in sources.items():
                if e in s:
                    ent_hits.append([i['id'], e, p])
    return {'verbatim_hits': verbatim, 'entity_hits': ent_hits,
            'checked_texts': len(held_lines) + len(held_texts), 'sources': sorted(sources)}


def manifest():
    return {'label': LABEL, 'sha256': {p: sha(p) for p in FROZEN + PINNED}}


def corrected_view(binary):
    """Same sets with the corrected-gold relabel applied (old-gold stays in the main table)."""
    import tempfile
    corr = {}
    for ln in (ROOT / CORR).read_text(encoding='utf-8').split('\n'):
        if ln and not ln.startswith('#'):
            corr[ln.split(' | ')[1]] = ln
    out = {}
    for name, path in (('in_sample', 'tests/reader_eval.txt'), ('heldout-v1', MECH['heldout-v1'])):
        lines = []
        for ln in (ROOT / path).read_text(encoding='utf-8').split('\n'):
            parts = ln.split(' | ')
            lines.append(corr.get(parts[1], ln) if len(parts) > 1 and parts[1] in corr and not ln.startswith('#') else ln)
        with tempfile.NamedTemporaryFile('w', suffix='.txt', delete=False, encoding='utf-8') as f:
            f.write('\n'.join(lines))
        r = mechanics(binary, f.name)
        out[name] = {k: r[k] for k in ('precision', 'recall', 'f1', 'false_extraction_fixtures')}
    return out


def md(card):
    L = ['# L0 report card v1', '', 'Label: ' + LABEL + '. Baseline before any L1 work; three separate tracks, never one blended score.',
         'Binary: ' + card['binary_id'], '']
    m = card['mechanics']
    L += ['## 1. Mechanics (sentence to triple, triple + polarity)', '',
          '| set | P | R | F1 | false-extraction fixtures |', '|---|---|---|---|---|']
    for k in m:
        t = 'reader_eval.txt (IN-SAMPLE, patterns were built on it)' if k == 'in_sample' else 'mechanics-' + k + ' (HELD-OUT)'
        r = m[k]
        L.append('| %s | %s | %s | %s | %s |' % (t, r['precision'], r['recall'], r['f1'], r['false_extraction_fixtures']))
        if k != 'in_sample':
            for lang, rl in r['by_lang'].items():
                L.append('| &nbsp;&nbsp;%s %s | %s | %s | %s | |' % (k.split(' ')[0], lang, rl['precision'], rl['recall'], rl['f1']))
    for k in m:
        if k != 'in_sample' and m[k]['misses']:
            L += ['', 'Misses in mechanics-' + k + ' (gold triples not produced):']
            for s, g in m[k]['misses']:
                L.append('- ' + s + ' -> ' + '; '.join('/'.join(x) for x in g))
    cv = card.get('corrected_gold_view')
    if cv:
        L += ['', 'Corrected-gold view (two obsolete "unmatched" fixtures relabelled via tests/l0/mechanics-corrected-gold-v1.txt; frozen/pinned files untouched):', '',
              '| set | P | R | F1 | false-extraction fixtures |', '|---|---|---|---|---|']
        for k, r in cv.items():
            L.append('| %s (corrected gold) | %s | %s | %s | %s |' % (k, r['precision'], r['recall'], r['f1'], r['false_extraction_fixtures']))
    u = card['understanding']
    L += ['', '## 2. Understanding (frozen Thai eval, class match from reply opening)', '',
          'Build: %s. Parse rate = turns not answered "ไม่เข้าใจ". Wrong-parse = a parsed reply of the wrong class (incl. answering when it should abstain). Class match does NOT prove the content is right.' % u['examinee_build'], '',
          '| category | turns | parse rate | class match | unparsed | honest abstain miss | wrong answer | wrong class |', '|---|---|---|---|---|---|---|---|']
    for k, r in [('ALL', u['overall'])] + list(u['by_category'].items()):
        L.append('| %s | %d | %s | %d | %d | %d | %d | %d |' % (k, r['turns'], r['parse_rate'], r['class_match'], r['unparsed'], r['honest_abstain_miss'], r['wrong_answer'], r['wrong_class']))
    L += ['', '## 3. Knowledge (Thai QA, answer / wrong / abstain)', '',
          '| split | n | answer correct | abstain ok (never taught) | abstain miss | wrong | unparsed |', '|---|---|---|---|---|---|---|']
    for s, c in card['knowledge'].items():
        L.append('| %s | %d | %d | %d | %d | %d | %d |' % (s, c['n'], c.get('answer_correct', 0), c.get('abstain_ok', 0), c.get('abstain_miss', 0), c.get('wrong', 0), c.get('unparsed', 0)))
    L += ['', 'Small n (28 scenarios, doc-level split by sha256 parity). Treat as a smoke baseline, not a benchmark.']
    i = card['integrity']
    L += ['', '## Integrity', '',
          '- frozen/pinned files unchanged vs manifest: %s' % i['hashes_ok'],
          '- doc-level split mismatches: %d of %d items' % (len(i['splits']['split_mismatches']), i['splits']['items']),
          '- held-out verbatim hits in frozen corpus, dev set or sources: %d' % len(i['leakage']['verbatim_hits']),
          '- held-out named-entity hits: %d' % len(i['leakage']['entity_hits']),
          '', 'Limits: all sets are AI-authored and not human-validated; no L1 claim should rest on them alone.']
    return '\n'.join(L) + '\n'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--binary')
    ap.add_argument('--replies')
    ap.add_argument('--out')
    ap.add_argument('--pin', action='store_true')
    a = ap.parse_args()
    mp = ROOT / 'tests/l0/l0-manifest.json'
    if a.pin:
        mp.write_text(json.dumps(manifest(), indent=1, sort_keys=True) + '\n')
        print('pinned', mp)
        return
    if not (a.binary and a.replies):
        ap.error('--binary and --replies are required')
    pinned = json.loads(mp.read_text())['sha256']
    now = manifest()['sha256']
    drift = [p for p in now if pinned.get(p) != now[p]]
    card = {'label': LABEL, 'binary_id': hashlib.sha256(Path(a.binary).read_bytes()).hexdigest()[:16],
            'mechanics': dict([('in_sample', mechanics(a.binary, 'tests/reader_eval.txt'))] +
                              [(k, mechanics(a.binary, v)) for k, v in MECH.items()]),
            'understanding': understanding(a.replies)}
    card['corrected_gold_view'] = corrected_view(a.binary)
    card['knowledge'], card['knowledge_detail'] = {}, []
    for k, v in QA.items():
        kn, dt = knowledge(a.binary, v)
        for sp, c in kn.items():
            card['knowledge'][k + ' / ' + sp] = c
        card['knowledge_detail'] += dt
    card['integrity'] = {'hashes_ok': not drift, 'hash_drift': drift,
                         'splits': check_splits(), 'leakage': leakage()}
    if a.out:
        (ROOT / (a.out + '.json')).write_text(json.dumps(card, ensure_ascii=False, indent=1) + '\n')
        (ROOT / (a.out + '.md')).write_text(md(card))
    print(md(card))
    if drift or card['integrity']['leakage']['verbatim_hits'] or card['integrity']['splits']['split_mismatches']:
        sys.exit(1)


if __name__ == '__main__':
    main()
