#!/usr/bin/env python3
"""RV reverse relation enumeration ('what does X have', 'what can X do') through the real native repl
and the Python Oracle. AI-authored fixtures, NOT human validation. Lists only taught has/can edges (own or inherited
via is-a, using the existing _inherit verdicts); negatives and contradictions are listed separately. Oracle parity and
the cross-check against the existing 'does X have Y' / 'can X V' answers are consistency evidence from the same
algorithm, not independent semantic validation. RV_BASE_BIN names a repl built from the base commit.
Run: python3 tests/test_agent_relenum.py"""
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
BASE = os.environ.get('RV_BASE_BIN')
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




def Q(*lines):
    return session(list(lines))[0]


# 1 has, own + inherited + negative + contradiction, article variants of the asked object
T = ['remember a bird has a tail', 'remember a penguin is a bird', 'remember a fish has a tail', 'remember a snake does not have a tail',
     'remember a cow has a tail', 'remember a cow does not have a tail']
rep = Q(*T, 'what has a tail', 'what has tail')
check('has: direct, inherited (via parent), taught not, taught both ways; article variants agree',
      rep[6] == 'taught what has a tail: a bird, a fish and a penguin (via a bird); taught not: a snake; taught both ways: a cow'
      and rep[7] == 'taught what has tail: a bird, a fish and a penguin (via a bird); taught not: a snake; taught both ways: a cow', rep[6:])
# every listed subject agrees with the existing question; every asked-about subject is listed
ask = Q(*T, 'does a bird have a tail', 'does a penguin have a tail', 'does a fish have a tail', 'does a snake have a tail', 'does a cow have a tail')
check('cross-check against existing does-X-have verdicts', ask[6].startswith('yes') and ask[7].startswith('yes') and ask[8].startswith('yes')
      and ask[9].startswith('no') and ask[10].startswith('i was taught both'), ask[6:])
# can form, child negative beats parent positive
rep = Q('remember a bird can fly', 'remember a penguin is a bird', 'remember a penguin cannot fly', 'what can fly', 'what can a bird do')
check('can: positive, child negative; forward-shaped "what can X do" is stays with the forward form',
      rep[3] == 'taught what can fly: a bird; taught not: a penguin' and rep[4] == 'taught: a bird can fly', rep[3:])
# nothing taught / unknown object
rep = Q('remember a bird has a tail', 'what has a wing', 'what has', 'what can', 'what can do', 'what has  ')
check('unknown object, empty and degenerate forms stay "i do not understand"', all(x == 'i do not understand' for x in rep[1:]), rep)
rep = Q('remember a snake does not have a tail', 'what has a tail')
check('negative-only: "nothing taught as true" plus the negative, never "not taught"', rep[1] == 'nothing taught as true for what has a tail; taught not: a snake', rep)
# deep is-a: descendants beyond direct children, depth 8 vs 9 against the ordinary question
for hops in (8, 9):
    ch = ['remember a d%d is a d%d' % (i, i + 1) for i in range(hops)] + ['remember a d%d has a root' % hops]
    rep = Q(*(ch + ['what has a root', 'does a d0 have a root']))
    listed = 'a d0 (via' in rep[len(ch)]
    check('depth %d hops: d0 listed == existing question says yes (listed=%s)' % (hops, listed), listed == rep[len(ch) + 1].startswith('yes'), rep[len(ch):])
# forgotten subject and forgotten parent disappear
rep = Q('remember a bird has a tail', 'remember a sparrow is a bird', 'what has a tail', 'forget a sparrow', 'what has a tail', 'forget a bird', 'what has a tail')
check('forget removes the subject; forgotten parent drops inherited rows (and the form returns to unknown)',
      rep[2] == 'taught what has a tail: a bird and a sparrow (via a bird)' and rep[4] == 'taught what has a tail: a bird' and rep[6] == 'i do not understand', rep)
# multiple parents, equal distance positive vs negative
rep = Q('remember a x is a p1', 'remember a x is a p2', 'remember a p1 has a leg', 'remember a p2 does not have a leg', 'what has a leg', 'does a x have a leg')
check('equal-distance conflict: list agrees with the existing answer', ('a x' in rep[4].split('taught both ways')[-1]) == rep[5].startswith('i was taught both'), rep[4:])
# cap 20 with no double "and"
many = ['remember a thing%d has a spot' % i for i in range(23)]
rep = Q(*(many + ['what has a spot']))
check('cap 20 then ", and 3 more"', rep[-1].endswith(', and 3 more') and rep[-1].count('thing') == 20 and ' and thing' not in rep[-1], rep[-1])
# quoted / command-shaped objects: not executed, not vetoed as entities
rep = Q('remember a bird has a tail', 'remember a thing has remember', 'what has remember', 'what has "forget a bird"', 'what has forget a bird', 'what has a tail?')
check('object merely named remember lists; quoted/command-shaped objects are inert and nothing is forgotten',
      rep[2] == 'taught what has remember: a thing' and rep[3] == 'i do not understand' and rep[4] == 'i do not understand' and rep[5].startswith('taught what has a tail'), rep)
# advisor-driven additions: multi-hop via (first parent), nearer negative beats farther positive, 20/21 boundary, forget + re-teach order
rep = Q('remember a eagle is a raptor', 'remember a raptor is a bird', 'remember a bird has wings', 'what has wings', 'does a eagle have wings')
check('3-level chain prints (via first parent) and agrees with the existing question', rep[3] == 'taught what has wings: a bird, a eagle (via a raptor) and a raptor (via a bird)' and rep[4].startswith('yes'), rep[3:])
rep = Q('remember a eagle is a raptor', 'remember a raptor is a bird', 'remember a bird has wings', 'remember a raptor does not have wings', 'what has wings', 'does a eagle have wings')
check('nearer negative beats farther positive, same as the existing answer', 'taught not: a raptor' in rep[4] and ('a eagle' in rep[4].split('taught not:')[-1]) == rep[5].startswith('no'), rep[4:])
for n in (20, 21):
    rep = Q(*(['remember a t%d has a spot' % i for i in range(n)] + ['what has a spot']))
    check('%d items: cap boundary' % n, (rep[-1].endswith(', and 1 more') and rep[-1].count('a t') == 20) if n == 21 else (' more' not in rep[-1] and rep[-1].count('a t') == 20), rep[-1][-60:])
rep = Q('remember a a1 is a b1', 'remember a c1 is a b1', 'remember a b1 has a leg', 'forget a a1', 'remember a a1 is a b1', 'what has a leg')
check('forget then re-teach keeps a deterministic order identical in Oracle', rep[5].startswith('taught what has a leg: a b1'), rep[5:])
rep = Q('remember a bird has a tail', 'what has happened', 'what can do', 'what can')
check('unrelated "what has/can ..." lines stay "i do not understand"', all(x == 'i do not understand' for x in rep[1:]), rep)
# writes nothing
Tq = T + ['remember a bird can fly']
_, m0 = session(Tq)
_, m1 = session(Tq + ['what has a tail', 'what can fly', 'what has nothing here', 'what can  '])
check('query leaves memory byte-identical', m0 == m1)
# non-matching lines identical to the base binary; the new lines were "i do not understand" there
if BASE:
    OTH = Tq + ['what is a bird', 'does a bird have a tail', 'what does a bird have', 'what can a bird do', 'what hasty bird', 'what candy', 'hello']
    a, ma = session(OTH); bb, mb = session(OTH, BASE)
    check('non-reverse lines identical to BASE binary (replies+memory)', a == bb and ma == mb, [(x, y) for x, y in zip(a, bb) if x != y])
    bb, _ = session(Tq + ['what has a tail', 'what can fly'], BASE)
    check('BASE answered both reverse lines "i do not understand"', all(x == 'i do not understand' for x in bb[len(Tq):]), bb[len(Tq):])
# Oracle parity (consistency evidence only)
PAR = [T + ['what has a tail', 'what has tail', 'what has a wing'], ['remember a bird can fly', 'remember a penguin is a bird', 'remember a penguin cannot fly', 'what can fly', 'what can a bird do'],
       many + ['what has a spot'], ['remember a x is a p1', 'remember a x is a p2', 'remember a p1 has a leg', 'remember a p2 does not have a leg', 'what has a leg'],
       ['remember a thing has remember', 'what has remember', 'what has "forget a bird"'],
       ['remember a a1 is a b1', 'remember a c1 is a b1', 'remember a b1 has a leg', 'forget a a1', 'remember a a1 is a b1', 'what has a leg'],
       ['remember a eagle is a raptor', 'remember a raptor is a bird', 'remember a bird has wings', 'remember a raptor does not have wings', 'what has wings']]
ok = True
for conv in PAR:
    nat = session(conv)[0]
    o = Oracle()
    orc = [o.respond(x) for x in conv]
    if nat != [x.strip('\n') for x in orc]:
        ok = False
        print('  parity diff', [(x, y) for x, y in zip(nat, orc) if x != y])
check('Oracle == native repl on %d conversations' % len(PAR), ok)
print('%d failures' % fails)
sys.exit(1 if fails else 0)
