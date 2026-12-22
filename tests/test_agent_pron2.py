#!/usr/bin/env python3
"""PRON2 EXPERIMENTAL: opt-in stateful Thai pronoun clarification, through the
real native repl and the Python Oracle. AI-authored fixtures, NOT human
validation. The path is OFF unless HS_AGENT_PRON2=1 is in the environment of
the repl (key absent otherwise, never persisted). Legacy behaviour with the
flag absent is pinned by test_agent_thai_pron.py and test_agent_core.py;
this suite re-checks the flag-absent legacy replies and, if PRON2_BASE_BIN
names a repl built from the base commit, a same-input differential against it.
Run: python3 tests/test_agent_pron2.py"""
import os, subprocess, sys, tempfile, importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
fails = 0


def check(name, cond, detail=''):
    global fails
    print(('ok   ' if cond else 'FAIL ') + name + ('' if cond else ' ' + str(detail)[:600]))
    fails += 0 if cond else 1


tmp = tempfile.mkdtemp()
exe = os.path.join(tmp, 'repl')
r = subprocess.run([sys.executable, str(ROOT / 'hs.py'), 'build', str(ROOT / 'agent' / 'repl.holy'), '-o', exe],
                   capture_output=True, text=True, timeout=300)
assert r.returncode == 0, r.stderr[-800:]
BASE = os.environ.get('PRON2_BASE_BIN')
# The Oracle is the part of test_agent_core.py before its corpus code
# (module-level defs, constants and class Oracle end before "rng =").
_src = (ROOT / 'tests' / 'test_agent_core.py').read_text(encoding='utf-8')
_ns = {'__file__': str(ROOT / 'tests' / 'test_agent_core.py'), '__name__': 'oracle_only'}
exec(compile(_src[:_src.index('\nrng = random.Random(')], 'oracle', 'exec'), _ns)
Oracle = _ns['Oracle']


def session(lines, flag, binary=None):
    d = tempfile.mkdtemp(dir=tmp)
    env = dict(os.environ)
    env['HS_AGENT_STATE_DIR'] = str(d)
    env.pop('HS_AGENT_PRON2', None)
    if flag:
        env['HS_AGENT_PRON2'] = '1'
    p = subprocess.run([binary or exe], input='\n'.join(lines + ['quit']) + '\n', cwd=d, capture_output=True,
                       text=True, timeout=120, env=env)
    mem = Path(d, 'agent-memory.json')
    return p.stdout.split('\n')[1:1 + len(lines)], (mem.read_bytes() if mem.exists() else b'')


ASK_PREFIX = 'หมายถึง '
T2 = ['จำไว้ว่าแมวเป็นสัตว์เลี้ยง', 'จำไว้ว่าหมาเป็นสัตว์เลี้ยง']  # Thai teach fills the R7 referent set
Q = 'มันเป็นสัตว์เลี้ยงไหม'

# 1 visible candidates: topic first, then the other recent key; reply is a question only
rep, mem = session(T2 + [Q], True)
check('ask lists topic first then the other live recent key, in Thai', rep[2].startswith(ASK_PREFIX + 'หมา หรือ แมว'), rep)
_, mem0 = session(T2, True)
check('ask writes no fact (memory file byte-identical)', mem == mem0)

# 2 exact resolution preserves the original question
rep, mem = session(T2 + [Q, 'แมว'], True)
ctl, _ = session(T2 + ['แมวเป็นสัตว์เลี้ยงไหม'], True)
check('naming a candidate answers the original question about it (== direct ask)', rep[3] == ctl[2], (rep, ctl))
check('resolution writes no fact', mem == mem0)
rep, _ = session(T2 + [Q, ' แมว '], True)
check('outer whitespace around the name is trimmed', rep[3] == ctl[2], rep)

# 3 every supported form resolves to the explicit form
FORMS = ['{} อยู่ไหน', '{} คืออะไร', '{} หมายความว่าอะไร', 'เกี่ยวกับ {}', '{} คือ สัตว์ หรือไม่', '{} เป็น สัตว์ ไหม', '{}เป็นสัตว์ไหม']
T3 = ['remember แมว อยู่ บ้าน', 'remember หมา เป็น สัตว์']
T3 = ['จำไว้ว่าแมวอยู่บ้าน', 'จำไว้ว่าหมาเป็นสัตว์']
# '{} คืออะไร' with a live topic is answered from the topic by the existing
# R3a front door before _pron_clarify is reached: legacy, unchanged by the flag.
rep_on, _ = session(T3 + ['มัน คืออะไร'], True)
rep_off, _ = session(T3 + ['มัน คืออะไร'], False)
check("form '{} คืออะไร' with a live topic is NOT clarified (front door answers from topic), identical flag on/off", rep_on == rep_off and not rep_on[2].startswith(ASK_PREFIX), rep_on)
for f in FORMS:
    if f == '{} คืออะไร':
        continue
    rep, _ = session(T3 + [f.format('มัน'), 'หมา'], True)
    ctl, _ = session(T3 + [f.format('หมา')], True)
    check('form %r: resolution == direct ask about the chosen candidate' % f, rep[2].startswith(ASK_PREFIX) and rep[3] == ctl[2], (rep, ctl))

# 4 non-matching next lines drop the pending and equal the no-ask control at the same state
for name, nxt in (('unknown name', 'ช้าง'), ('cancel', 'ไม่'), ('cancel en', 'no'), ('unrelated question', 'หมา คืออะไร'),
                  ('unrelated teach', 'จำไว้ว่าม้าเป็นสัตว์'), ('help', 'help'), ('what else', 'what else')):
    rep, mem = session(T2 + [Q, nxt], True)
    ctl, memc = session(T2 + [nxt], True)
    check('drop, %s: reply and memory equal the no-ask control' % name, rep[3] == ctl[2] and mem == memc, (rep, ctl))
rep, _ = session(T2 + [Q, 'ช้าง', 'แมว'], True)
ctl, _ = session(T2 + ['ช้าง', 'แมว'], True)
check('pending is one turn: a name after a dropped line is not resolved', rep[4] == ctl[3], (rep, ctl))
rep, _ = session(T2 + [Q, 'แมว', 'แมว'], True)
ctl, _ = session(T2 + ['แมวเป็นสัตว์เลี้ยงไหม', 'แมว'], True)
check('after resolution a second name is an ordinary line', rep[4] == ctl[3], (rep, ctl))

# 5 stale: forget / correction / reset-like lines are lines, so they drop pending
rep, _ = session(T2 + [Q, 'forget แมว', 'แมว'], True)
ctl, _ = session(T2 + ['forget แมว', 'แมว'], True)
check('forget the candidate then name it: never answered, equals control', rep[3:] == ctl[2:] and 'สัตว์เลี้ยง' not in rep[4].replace('หมา', ''), (rep, ctl))
rep, _ = session(T2 + [Q, 'ลืมแมว', 'แมว'], True)
ctl, _ = session(T2 + ['ลืมแมว', 'แมว'], True)
check('Thai forget then name: equals control', rep[3:] == ctl[2:], (rep, ctl))

# 5b repl-only commands never reach respond; they must still drop the pending
rep, _ = session(T2 + [Q, 'patterns', 'แมว'], True)
ctl, _ = session(T2 + ['patterns', 'แมว'], True)
check('repl-only command between ask and name drops the pending (name == control)', rep[4] == ctl[3] and not rep[4].startswith('yes'), (rep, ctl))
rep, _ = session(T2 + [Q, 'selfeval', 'แมว'], True)
ctl, _ = session(T2 + ['selfeval', 'แมว'], True)
check('selfeval between ask and name drops the pending', rep[4] == ctl[3], (rep, ctl))

# 5c every repl-only branch of the repl dispatch (read url, patterns manifest accept,
# selfeval, patterns; quit ends the session) drops the pending
for cmd in ('read url ftp://x.invalid/a', 'patterns manifest accept', 'selfeval', 'patterns', 'patterns list'):
    rep, _ = session(T2 + [Q, cmd, 'แมว'], True)
    ctl, _ = session(T2 + [cmd, 'แมว'], True)
    check('repl-only branch %r drops the pending (name == control, not a resolution)' % cmd, rep[4] == ctl[3] and not rep[4].startswith('yes:'), (rep, ctl))

# 5d alias vs key: displayed names are live keys; an alias spelling is never a candidate
AL = ['remember แมว อยู่ บ้าน', 'remember หมา อยู่ สวน', 'เจ้านาย means หมา']
al, _ = session(AL + ['เจ้านาย อยู่ไหน'], True)
check('alias fixture works as an alias (เจ้านาย resolves to หมา)', 'สวน' in al[3], al)
T4 = ['จำไว้ว่าแมวเป็นสัตว์เลี้ยง', 'จำไว้ว่าหมาเป็นสัตว์เลี้ยง', 'เจ้านาย means หมา']
rep, _ = session(T4 + [Q, 'เจ้านาย'], True)
ctl, _ = session(T4 + ['เจ้านาย'], True)
check('typing an ALIAS spelling after the ask is not a candidate: dropped, equals control', rep[3].startswith(ASK_PREFIX) and rep[4] == ctl[3], (rep, ctl))
# an alias whose spelling equals a displayed live key: the live key wins (_resolve checks keys first)
T5 = ['จำไว้ว่าแมวเป็นสัตว์เลี้ยง', 'จำไว้ว่าหมาเป็นสัตว์เลี้ยง', 'แมว means หมา']
rep, _ = session(T5 + [Q, 'แมว'], True)
ctl, _ = session(T5 + ['แมวเป็นสัตว์เลี้ยงไหม'], True)
chk, _ = session(T5 + ['หมาเป็นสัตว์เลี้ยงไหม'], True)
check('key spelled like an alias: resolution targets the displayed live key, same as the direct ask (alias fixture=%r)' % T5[2],
      rep[4] == ctl[3] and rep[4] != chk[3], (rep, ctl, chk))
print('  info: T5 replies', rep[2:], '| direct', ctl[2:], '| other key', chk[2:])

# 6 pending recursion: a new pronoun question replaces the pending, no stack
rep, _ = session(T2 + [Q, 'มัน อยู่ไหน', 'แมว'], True)
ctl, _ = session(T2 + ['แมว อยู่ไหน'], True)
check('second pronoun question replaces pending; name resolves the NEW question', rep[3] == ctl[2] if False else rep[4] == ctl[2], (rep, ctl))

# 7 single candidate: asks, does not answer; naming resolves
rep, _ = session(['remember แมว อยู่ บ้าน', 'remember หมา อยู่ สวน', 'มัน อยู่ไหน', 'หมา'], True)
ctl, _ = session(['remember แมว อยู่ บ้าน', 'remember หมา อยู่ สวน', 'หมา อยู่ไหน'], True)
check('single candidate asks (no silent answer), naming it answers', rep[2] == 'หมายถึง หมาครับ? พิมพ์ชื่อที่หมายถึง' and rep[3] == ctl[2], (rep, ctl))
rep, _ = session(['remember แมว อยู่ บ้าน', 'remember หมา อยู่ สวน', 'มัน อยู่ไหน', 'yes'], True)
ctl, _ = session(['remember แมว อยู่ บ้าน', 'remember หมา อยู่ สวน', 'yes'], True)
check('yes is not a v1 answer: dropped, equals control', rep[3] == ctl[2], (rep, ctl))

# 8 no-topic and unsupported forms stay legacy with the flag on
NOTOP = 'clarify: which thing do you mean by %s? say its name'
rep, mem = session(['มัน อยู่ไหน', 'แมว'], True)
check('flag on, no topic: legacy prompt, no pending', rep[0] == NOTOP % 'มัน' and rep[1] == session(['มัน อยู่ไหน', 'แมว'], False)[0][1], rep)
rep_on, _ = session(['ที่ นั่น มี อะไร บ้าง', 'เธอ อยู่ ที่ไหน', 'คน นั้น คือ ใคร'], True)
rep_off, _ = session(['ที่ นั่น มี อะไร บ้าง', 'เธอ อยู่ ที่ไหน', 'คน นั้น คือ ใคร'], False)
check('flag on, unsupported forms: identical to flag off', rep_on == rep_off)

# 9 flag absent is legacy; flag-on non-pronoun conversation is identical
legacy = T2 + [Q, 'แมว']
rep, _ = session(legacy, False)
check('flag absent: legacy English clarification and fragment as before',
      rep[2] == 'did you mean หมา? clarify by saying the name' and rep[3] == 'ไม่เข้าใจครับ', rep)
NONPRON = T2 + ['แมว คืออะไร', 'หมาเป็นสัตว์เลี้ยงไหม', 'remember ม้า อยู่ ทุ่ง', 'ม้า อยู่ไหน', 'forget ม้า', 'what do you know', 'list', 'ช้าง อยู่ไหน', 'help']
a, ma = session(NONPRON, False)
b, mb = session(NONPRON, True)
check('flag on, non-pronoun conversation: replies and memory identical to flag off', a == b and ma == mb)
if BASE:
    for conv in (legacy, NONPRON, ['มัน อยู่ไหน'] + T2 + [Q, 'ช้าง']):
        x, mx = session(conv, False)
        y, my = session(conv, False, BASE)
        check('flag absent == BASE binary on %d lines (replies+memory)' % len(conv), x == y and mx == my, (x, y))

# 10 Oracle parity (flag on and off)
def oracle_replies(lines, flag):
    o = Oracle()
    o.pron2 = flag
    return [o.respond(x) for x in lines]


PARITY = [T2 + [Q, 'แมว'], T2 + [Q, 'ช้าง', 'แมว'], T2 + [Q, 'forget แมว', 'แมว'], T2 + [Q, 'มัน อยู่ไหน', 'แมว'],
          T2 + ['เกี่ยวกับ มัน', 'หมา'], T2 + ['มัน คือ สัตว์ หรือไม่', 'ไม่', 'แมว'],
          ['remember แมว อยู่ บ้าน', 'remember หมา อยู่ สวน', 'มัน อยู่ไหน', 'หมา'], ['มัน อยู่ไหน', 'แมว'], NONPRON, T3 + ['มัน อยู่ไหน', 'หมา', 'มัน คืออะไร', 'แมว']]
for flag in (False, True):
    ok = True
    for conv in PARITY:
        nat, _ = session(conv, flag)
        orc = oracle_replies(conv, flag)
        if nat != [x.strip('\n') for x in orc]:
            ok = False
            print('  parity diff', flag, conv, nat, orc)
    check('Oracle == native repl on %d conversations, flag %s' % (len(PARITY), 'on' if flag else 'off'), ok)
print('%d failures' % fails)
sys.exit(1 if fails else 0)
