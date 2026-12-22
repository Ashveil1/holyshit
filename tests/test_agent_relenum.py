#!/usr/bin/env python3
"""RE forward relation enumeration ('what does X have', 'what can X do') through the real native repl
and the Python Oracle. AI-authored fixtures, NOT human validation. Lists only taught has/can edges (own or inherited
via is-a, using the existing _inherit verdicts); negatives and contradictions are listed separately. Oracle parity and
the cross-check against the existing 'does X have Y' / 'can X V' answers are consistency evidence from the same
algorithm, not independent semantic validation. RE_BASE_BIN names a repl built from the base commit.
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
BASE = os.environ.get('RE_BASE_BIN')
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



TB = ['remember a bird is an animal', 'remember an animal has a heart', 'remember a bird has wings', 'remember a bird cannot swim',
      'remember a bird can fly', 'remember a bird has a tail', 'remember a bird does not have a tail', 'remember a bird can sing',
      'remember an animal cannot sing', 'remember a rock is hard']
n = len(TB)


def Q(q, teach=TB):
    return session(teach + [q])[0][len(teach)]


check('has: direct, inherited (via first parent), contradiction separate', Q('what does a bird have') == 'taught: a bird has wings and a heart (via an animal); taught both ways: a tail', Q('what does a bird have'))
check('can: direct positive and taught negative separate; direct positive beats inherited negative (existing _inherit rule)', Q('what can a bird do') == 'taught: a bird can fly and sing; taught not: swim', Q('what can a bird do'))
check('negative-only: does not claim "not taught anything" (something was taught)', Q('what can an animal do') == 'nothing taught as true for an animal; taught not: sing', Q('what can an animal do'))
rep, _ = session(['remember a bird has a wing', 'remember a bird does not have a wing', 'what does a bird have'])
check('contradiction-only: does not claim "not taught anything"', rep[2] == 'nothing taught as true for a bird; taught both ways: a wing', rep)
rep, _ = session(['remember birds have a wing', 'what do birds have', 'what does birds have'])
check('verb agreement follows the asked form (what do -> have)', rep[1] == 'taught: birds have a wing' and rep[2] == 'taught: birds has a wing', rep)
check('known key with nothing: explicit empty reply', Q('what does a rock have') == 'i was not taught anything a rock has' and Q('what can a rock do') == 'i was not taught anything a rock can do')
check('article variants resolve through the existing identity (bird == a bird)', Q('what does bird have') == 'taught: bird has wings and a heart (via an animal); taught both ways: a tail')
check('"what do X have" form lists for an exact stored key, verb follows the form', Q('what do bird have') == 'taught: bird have wings and a heart (via an animal); taught both ways: a tail')
for u in ['what does a fish have', 'what do birds have', 'what does "a bird" have', 'what does a bird have;', 'what does remember have', 'what can a fish do']:
    check('unsupported/unknown stays unchanged: %r' % u, Q(u) == 'i do not understand', Q(u))
rep, _ = session(TB + ['does a bird have wings', 'does a bird have a heart', 'does a bird have a tail', 'can a bird fly', 'can a bird sing', 'can a bird swim', 'does a bird have a wing'])
check('each listed positive is a yes in the existing question, negative/contradiction match', rep[n].startswith('yes') and rep[n + 1].startswith('yes') and rep[n + 2].startswith('i was taught both') and rep[n + 3].startswith('yes') and rep[n + 4].startswith('yes') and rep[n + 5].startswith('no'), rep[n:])
check('object spelling is not folded: "a wing" is not asked into existence', not rep[n + 6].startswith('yes'), rep[n + 6])
rep, _ = session(TB + ['forget an animal', 'what does a bird have'])
check('forget of the parent key drops its inherited items', rep[n + 1] == 'taught: a bird has wings; taught both ways: a tail', rep[n:])
rep, _ = session(['what does a cat have', 'what can a cat do'])
check('empty store: unsupported reply unchanged', rep == ['i do not understand', 'i do not understand'], rep)
rep, _ = session(['remember a cat is a feline', 'remember a feline is a cat', 'remember a feline has fur', 'what does a cat have', 'what does a feline have'])
check('is-a cycle terminates and lists the inherited item', rep[3] == 'taught: a cat has fur (via a feline)' and rep[4] == 'taught: a feline has fur', rep)
chain = ['remember a c%d is a c%d' % (i, i + 1) for i in range(10)] + ['remember a c10 has a root']
rep, _ = session(chain + ['what does a c0 have', 'does a c0 have a root'])
k = len(chain)
check('depth limit agrees with the existing has question', rep[k].startswith('a c0 has') == rep[k + 1].startswith('yes'), rep[k:])
many = ['remember a gadget has part%d' % i for i in range(23)]
rep, _ = session(many + ['what does a gadget have'])
check('cap 20 then ", and 3 more" (no double and)', rep[-1].endswith(', and 3 more') and rep[-1].count('part') == 20 and ' and part' not in rep[-1], rep[-1])
rep, _ = session(['remember a lamp is a machine', 'remember a lamp has a bulb', 'remember a bulb can glow', 'what can a lamp do', 'can a lamp glow'])
check('rule-derived "can" conclusions are not listed (only taught/inherited edges)', rep[3] == 'i was not taught anything a lamp can do', rep[3:])
# articles: a wing / an egg / bare feathers, parent positive vs child negative, insertion order
AR = ['remember a bird has a wing', 'remember a bird has an egg', 'remember a bird has feathers', 'remember a penguin is a bird', 'remember a penguin does not have a wing']
rep, _ = session(AR + ['what does a bird have', 'what does a penguin have', 'does a penguin have a wing', 'does a penguin have an egg', 'does a penguin have feathers'])
check('article variants: nothing omitted (a wing, an egg, bare feathers), child negative beats parent positive, agrees with does-X-have',
      rep[5] == 'taught: a bird has a wing, an egg and feathers' and rep[6] == 'taught: a penguin has an egg (via a bird) and feathers (via a bird); taught not: a wing' and rep[7].startswith('no') and rep[8].startswith('yes') and rep[9].startswith('yes'), rep[5:])
rep2, _ = session(list(reversed(AR[:3])) + AR[3:] + ['what does a bird have'])
check('insertion order changes only display order, not membership', sorted(rep2[-1][len('taught: a bird has '):].replace(' and ', ', ').split(', ')) == sorted(['a wing', 'an egg', 'feathers']), rep2[-1])
# depth boundary agrees with the existing question (8 hops reach, 9 do not)
for hops in (8, 9):
    ch = ['remember a d%d is a d%d' % (i, i + 1) for i in range(hops)] + ['remember a d%d has a root' % hops]
    rep, _ = session(ch + ['what does a d0 have', 'does a d0 have a root'])
    listed = rep[len(ch)].startswith('taught: a d0 has')
    check('depth %d hops: listing == existing question (listed=%s)' % (hops, listed), listed == rep[len(ch) + 1].startswith('yes'), rep[len(ch):])
# equal-distance multiple parents: positive via one, negative via the other
rep, _ = session(['remember a x is a p1', 'remember a x is a p2', 'remember a p1 has a leg', 'remember a p2 does not have a leg', 'what does a x have', 'does a x have a leg'])
check('equal-distance positive and negative parents agree with the existing answer', ('a leg' in rep[4].split('taught both ways')[-1]) == rep[5].startswith('i was taught both'), rep[4:])
rep, _ = session(['remember you can sing', 'what do you have', 'what does you have'])
check('empty wording keeps the asked verb (what do you have)', rep[1] == 'i was not taught anything you have' and rep[2] == 'i was not taught anything you has', rep)
rep, _ = session(['remember a bird has wings', 'forget a bird', 'what does a bird have', 'remember a bird has wings', 'remember a sparrow is a bird', 'forget a sparrow', 'what does a sparrow have', 'what does a bird have'])
check('forgotten X is unknown again, parent unaffected', rep[2] == 'i do not understand' and rep[6] == 'i do not understand' and rep[7] == 'taught: a bird has wings', rep)
rep, _ = session(['remember remember has a verb', 'remember a bird has wings', 'what does remember have', 'what does "forget a bird" have', 'what does forget a bird have', 'what does a bird have?'])
check('entity merely named remember is listed; quoted/command-shaped subjects are not executed (bird intact)', rep[2] == 'taught: remember has a verb' and rep[3] == 'i do not understand' and rep[4] == 'i do not understand' and rep[5] == 'taught: a bird has wings', rep)
_, m0 = session(TB)
_, m1 = session(TB + ['what does a bird have', 'what can a bird do', 'what does a rock have', 'what does a fish have'])
check('listing writes nothing (memory byte-identical)', m0 == m1)
rep, _ = session(TB + ['mode explore', 'what can a bird do', 'hypotheses'])
b, _ = session(TB + ['mode explore', 'hypotheses'])
check('explore mode: listing records no hypotheses', rep[-1] == b[-1], (rep[-1], b[-1]))
SEQ = TB + ['what is a bird', 'what does a bird have', 'what else', 'what about it']
SEQ0 = TB + ['what is a bird', 'what else', 'what about it']
a, _ = session(SEQ); b, _ = session(SEQ0)
check('listing does not change topic/referent state', a[n + 2:] == b[n + 1:], (a[n:], b[n:]))
if BASE:
    OTH = TB + ['what is a bird', 'does a bird have wings', 'can a bird fly', 'what do you know about a bird', 'what does', 'what can do', 'what does have', 'what do you know', 'which has']
    a, ma = session(OTH); bb, mb = session(OTH, BASE)
    check('non-enumeration lines identical to BASE binary (replies+memory)', a == bb and ma == mb, [(x, y) for x, y in zip(a, bb) if x != y])
    LQ = ['what does a bird have', 'what can a bird do', 'what does a rock have']
    bb, _ = session(TB + LQ, BASE)
    check('BASE answered every enumeration line "i do not understand"', all(x == 'i do not understand' for x in bb[n:]), bb[n:])
PAR = [TB + ['what does a bird have', 'what can a bird do', 'what can an animal do', 'what does a rock have', 'what do bird have', 'what does bird have'],
       TB + ['forget an animal', 'what does a bird have', 'what does a fish have', 'what do birds have'], many + ['what does a gadget have'], chain + ['what does a c0 have'],
       TB + ['what does', 'what can do', 'what does have', 'what does  have', 'what does a bird have?']]
ok = True
for conv in PAR:
    nat, _ = session(conv)
    o = Oracle()
    orc = [o.respond(x) for x in conv]
    if nat != [x.strip('\n') for x in orc]:
        ok = False
        print('  parity diff', [(x, y) for x, y in zip(nat, orc) if x != y])
check('Oracle == native repl on %d conversations' % len(PAR), ok)
print('%d failures' % fails)
sys.exit(1 if fails else 0)
