"""Regression: an unspaced Thai sentence whose subject STARTS with ไม่มี ("there is no X") must not be
extracted as a POSITIVE fact (ไม่มีใครเป็นครู used to give (ไม่มีใคร, is-a, ครู, pos)). Abstention safeguard,
NOT an interpretation of the quantifier: legitimate names starting with ไม่มี are lost (listed below).
Checks Oracle thai_unspaced and the hosted interpreter. AI-authored / not human-validated."""
import subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
src = (ROOT / 'tests' / 'test_agent_core.py').read_text(encoding='utf-8')
ns = {'__file__': str(ROOT / 'tests' / 'test_agent_core.py'), '__name__': 'oracle_defs'}
exec(compile(src[:src.index('\ndef make_session')], 'test_agent_core.py', 'exec'), ns)
f = ns['thai_unspaced']
KEEP = [('แมวเป็นสัตว์', ['แมว', 'is-a', 'สัตว์', 'pos', 'thai-is-a']),
        ('เขาอยู่บ้าน', ['เขา', 'is-in', 'บ้าน', 'pos', 'thai-is-in']),
        ('แมวไม่เป็นสัตว์', ['แมว', 'is-a', 'สัตว์', 'neg', 'thai-not-is-a']),
        ('เขาเป็นคนที่ไม่มีบ้าน', ['เขา', 'is-a', 'คนที่ไม่มีบ้าน', 'pos', 'thai-is-a']),
        ('แมวเป็นสัตว์ไม่มีขน', ['แมว', 'is-a', 'สัตว์ไม่มีขน', 'pos', 'thai-is-a']),
        ('เด็กที่ไม่มีพ่อแม่เป็นเด็กกำพร้า', ['เด็กที่ไม่มีพ่อแม่', 'is-a', 'เด็กกำพร้า', 'pos', 'thai-is-a'])]
# lost by design (abstain): includes use-versus-mention names such as ไม่มีชื่อเป็นชื่อร้าน
ABSTAIN = ['ไม่มีใครเป็นครู', 'ไม่มีนกเป็นปลา', 'ไม่มีเสือเป็นสัตว์เลี้ยง', 'ไม่มีใครอยู่บ้าน', 'ไม่มีใครคือหมอ',
           'ไม่มีใครเป็นครูและคือหมอ', 'ไม่มีชื่อเป็นชื่อร้าน', 'ไม่มีใครเป็นครูแต่ครูอยู่บ้าน',
           'ไม่มีดเป็นของมีคม']  # last two: lost recall (multi-clause; ไม่+มีด boundary ambiguity)
# KNOWN GAPS: still extract a positive triple (mid-subject or other negators). Characterization only, not correctness.
GAPS = ['ไม่มีใครไม่เป็นหมอ', 'ตอนนี้ไม่มีใครเป็นครู', 'ว่าไม่มีใครเป็นครู', 'เขาไม่มีวันเป็นครู', 'ไม่เคยมีใครเป็นครู']
for s, want in KEEP:
    assert f(s) == want, (s, f(s))
for s in ABSTAIN:
    assert f(s) is None, (s, f(s))
# characterization only (non-gating): current outputs for the known gaps are printed, never asserted, so a later
# fix does not have to keep these outputs and nothing here claims they are correct
for s in GAPS:
    print('characterization (non-gating):', s, '->', f(s))
def repl(sent):
    with tempfile.TemporaryDirectory() as d:
        for n in ('agent', 'std'):
            if (ROOT / n).exists():
                (Path(d) / n).symlink_to(ROOT / n)
        r = subprocess.run([sys.executable, str(ROOT / 'interp.py'), str(ROOT / 'agent' / 'repl.holy')],
                           input='read %s\nreadings\nquit\n' % sent, capture_output=True, text=True, cwd=d, timeout=120)
    assert r.returncode == 0 and 'read-1' in r.stdout, (r.stdout[-300:], r.stderr[-300:])
    return r.stdout
for s in ABSTAIN:
    out = repl(s)
    assert 'support' not in out and 'candidates extracted (0 new' in out, (s, out[-300:])
for s, want in KEEP:
    out = repl(s)
    assert (' | %s | ' % want[1]) in out and ('%s support' % ('negative' if want[3] == 'neg' else 'positive')) in out, (s, out[-300:])
print('ok quantified-negation guard: %d keep, %d abstain, %d known-gap characterized (non-gating) (oracle + hosted interpreter)' % (len(KEEP), len(ABSTAIN), len(GAPS)))
