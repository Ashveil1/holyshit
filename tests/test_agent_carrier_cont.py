"""Regression: the L1.1 carrier lexicon treats เป็นผล as a carrier, which used to
hide 'X is a fruit' (Xเป็นผลไม้). The carrier is cancelled when ไม้ follows it;
other เป็นผล... carriers stay carriers. Checks Oracle thai_unspaced and the hosted
interpreter repl on fresh inputs, plus a pre-fix failure guard. AI-authored /
not human-validated."""
import subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
src = (ROOT / 'tests' / 'test_agent_core.py').read_text(encoding='utf-8')
ns = {'__file__': str(ROOT / 'tests' / 'test_agent_core.py'), '__name__': 'oracle_defs'}
exec(compile(src[:src.index('\ndef make_session')], 'test_agent_core.py', 'exec'), ns)
thai_unspaced = ns['thai_unspaced']
POS = [('มะม่วงเป็นผลไม้', 'มะม่วง', 'ผลไม้'), ('ลิ้นจี่เป็นผลไม้', 'ลิ้นจี่', 'ผลไม้'), ('ทุเรียนเป็นผลไม้', 'ทุเรียน', 'ผลไม้'),
       ('ส้มเป็นผลไม้กระป๋อง', 'ส้ม', 'ผลไม้กระป๋อง'), ('ส้มเป็นผลไม้ไทย', 'ส้ม', 'ผลไม้ไทย'),
       ('ส้มเป็นผลไม้และผัก', 'ส้ม', 'ผลไม้และผัก'), ('ผู้ชายเป็นผลไม้', 'ผู้ชาย', 'ผลไม้'),
       ('สิ่งของเป็นผลไม้', 'สิ่งของ', 'ผลไม้')]
# carrier kept: no extraction (as on origin/master). Includes minimal contrasts
# (เป็นผล / เป็นผลดี / เป็นผลไม่ดี) and every incomplete or nominalised subject seen
# to produce a new false extraction in the differential run.
NEG = ['ยานี้เป็นผลเสีย', 'ยานี้เป็นผลดี', 'ฝนตกเป็นผล', 'ยานี้เป็นผลไม่ดี', 'ส้มเป็นผล ไม้',
       'ความเป็นผลไม้ของมะม่วง', 'การเป็นผลไม้', 'ไม่มีความเป็นผลไม้',
       'สิ่งที่เป็นผลไม้', 'สิ่งเป็นผลไม้', 'ผู้ที่เป็นผลไม้', 'ผู้เป็นผลไม้', 'ผลไม้ที่เป็นผลไม้',
       'ความจริงเป็นผลไม้', 'ความรักเป็นผลไม้', 'การกินเป็นผลไม้', 'การบ้านเป็นผลไม้',
       'ข้อความเป็นผลไม้', 'ผู้จัดการเป็นผลไม้', 'อะไรเป็นผลไม้', 'ใครเป็นผลไม้',
       'ซึ่งเป็นผลไม้', 'ผู้ซึ่งเป็นผลไม้', 'สิ่งซึ่งเป็นผลไม้', 'ตัวเป็นผลไม้', 'อันเป็นผลไม้', 'อย่างเป็นผลไม้',
       'สองอย่างเป็นผลไม้', 'หนึ่งในเป็นผลไม้', 'ก็เป็นผลไม้', 'จะเป็นผลไม้', 'ยังเป็นผลไม้', 'เคยเป็นผลไม้', 'และเป็นผลไม้', 'แต่เป็นผลไม้', 'ใครก็ไม่เป็นผลไม้']
def repl(sent):
    with tempfile.TemporaryDirectory() as d:
        for n in ('agent', 'std'):
            if (ROOT / n).exists():
                (Path(d) / n).symlink_to(ROOT / n)
        r = subprocess.run([sys.executable, str(ROOT / 'interp.py'), str(ROOT / 'agent' / 'repl.holy')],
                           input='read %s\nreadings\nquit\n' % sent, capture_output=True, text=True, cwd=d, timeout=120)
    assert r.returncode == 0 and 'read-1' in r.stdout, (r.stdout[-300:], r.stderr[-300:])
    return r.stdout
for s, subj, obj in POS:
    o = thai_unspaced(s)
    assert o and o[:3] == [subj, 'is-a', obj], (s, o)
    out = repl(s)
    assert '%s | is-a | %s' % (subj, obj) in out, (s, out[-300:])
for s in NEG:
    assert thai_unspaced(s) is None, (s, thai_unspaced(s))
    assert 'no readings' in repl(s), s

print('ok carrier continuation: %d positive, %d carrier-kept (oracle == hosted interpreter)' % (len(POS), len(NEG)))
