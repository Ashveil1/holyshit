"""Characterization of a KNOWN GAP, not desired behavior.

The L1.1 lexicon carrier เป็นผล swallows every unspaced 'Xเป็นผลไม้' (X is a
fruit), so the Oracle extracts nothing for them. That is a false negative.
A scoped exception was tried and REJECTED: it enabled new false extractions
(see docs/L1_carrier_collision_findings.md). This test only records what the
current Oracle does, so a future design can see the baseline change. It does
not assert that hiding is correct. Frozen corpus untouched. AI-authored /
not human-validated."""
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
src = (ROOT / 'tests' / 'test_agent_core.py').read_text(encoding='utf-8')
ns = {'__file__': str(ROOT / 'tests' / 'test_agent_core.py'), '__name__': 'oracle_defs'}
exec(compile(src[:src.index('\ndef make_session')], 'test_agent_core.py', 'exec'), ns)
f = ns['thai_unspaced']
GAP = ['มะม่วงเป็นผลไม้', 'ส้มเป็นผลไม้', 'ลิ้นจี่เป็นผลไม้', 'ส้มเป็นผลไม้ไทย']
# Informational only: never fails. If the baseline changes (gap closed or shape
# changed), this prints a notice for review; it must not be read as a requirement
# that the false negatives persist.
changed = [s for s in GAP if f(s)]
if changed:
    print('NOTE: baseline changed for', changed, '- review against docs/L1_carrier_collision_findings.md')
print('info known-gap baseline: %d/%d fruit sentences yield no extraction (false negatives, not desired)' % (len(GAP) - len(changed), len(GAP)))
