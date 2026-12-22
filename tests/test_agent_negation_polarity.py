"""Regression: an unspaced Thai sentence with a negator before the relation word must never be
extracted as a POSITIVE fact whose subject ends in ไม่ (e.g. เขาจะไม่เป็นหมอ used to give
(เขาจะไม่, is-a, หมอ, pos)). The ไม่เป็น reading still works when the checks pass; otherwise abstain.
Checks Oracle thai_unspaced and the hosted interpreter. AI-authored / not human-validated."""
import subprocess, sys, tempfile
import os
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
src = (ROOT / 'tests' / 'test_agent_core.py').read_text(encoding='utf-8')
ns = {'__file__': str(ROOT / 'tests' / 'test_agent_core.py'), '__name__': 'oracle_defs'}
exec(compile(src[:src.index('\ndef make_session')], 'test_agent_core.py', 'exec'), ns)
f = ns['thai_unspaced']
# plain positives and plain negatives: must be unchanged
KEEP = [('แมวเป็นสัตว์', ['แมว', 'is-a', 'สัตว์', 'pos', 'thai-is-a']),
        ('เขาอยู่บ้าน', ['เขา', 'is-in', 'บ้าน', 'pos', 'thai-is-in']),
        ('นี่คือหมอ', ['นี่', 'means', 'หมอ', 'pos', 'thai-means']),
        ('แมวไม่เป็นสัตว์', ['แมว', 'is-a', 'สัตว์', 'neg', 'thai-not-is-a']),
        ('เขาเป็นหมอที่ไม่ดี', ['เขา', 'is-a', 'หมอที่ไม่ดี', 'pos', 'thai-is-a']),
        ('ส้มไม่เป็นผลไม้', ['ส้ม', 'is-a', 'ผลไม้', 'neg', 'thai-not-is-a'])]
# negated sentences that used to extract a positive fact ending in ไม่: now no positive extraction
ABSTAIN = ['เขาจะไม่เป็นหมอ', 'แมวจะไม่เป็นสัตว์', 'แมวเคยไม่เป็นสัตว์', 'เขาไม่อยู่บ้าน',
           'เขาจะไม่อยู่บ้าน', 'เขาไม่คือหมอ', 'ครูจะไม่คือหมอ', 'ไม่อยู่บ้าน', 'ไม่เป็นหมอ', 'เขายังไม่เป็นหมอ',
           'เขาจะไม่เป็นหมอที่เป็นครู', 'เขาจะไม่เป็นหมอและคือครู', 'เขาไม่อยู่ไม่อยู่บ้าน']
for s, want in KEEP:
    assert f(s) == want, (s, f(s))
for s in ABSTAIN:
    o = f(s)
    assert o is None, (s, o)  # whole sentence abstains: no fall-through to a later occurrence
def repl(sent):
    with tempfile.TemporaryDirectory() as d:
        for n in ('agent', 'std'):
            if (ROOT / n).exists():
                (Path(d) / n).symlink_to(ROOT / n)
        r = subprocess.run([sys.executable, str(ROOT / 'interp.py'), str(ROOT / 'agent' / 'repl.holy')],
                           input='read %s\nreadings\nquit\n' % sent, capture_output=True, text=True, cwd=d, env=dict(os.environ, HS_AGENT_STATE_DIR=str(d)), timeout=120)
    assert r.returncode == 0 and 'read-1' in r.stdout, (r.stdout[-300:], r.stderr[-300:])
    return r.stdout
for s in ABSTAIN:
    out = repl(s)
    assert 'support' not in out and 'candidates extracted (0 new' in out, (s, out[-300:])
for s, want in KEEP:
    out = repl(s)
    assert (' | %s | ' % want[1]) in out and ('%s support' % ('negative' if want[3] == 'neg' else 'positive')) in out, (s, out[-300:])
print('ok negation polarity: %d keep, %d abstain (oracle + hosted interpreter)' % (len(KEEP), len(ABSTAIN)))
