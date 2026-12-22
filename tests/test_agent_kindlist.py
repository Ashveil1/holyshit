#!/usr/bin/env python3
"""KL reverse is-a listing ('which animals do you know', 'list animals', ...) through the real native
repl and the Python Oracle. AI-authored fixtures, NOT human validation. Only lines that were 'i do not
understand' can reach the new branch; KL_BASE_BIN names a repl built from the base commit for a same-input
differential. Run: python3 tests/test_agent_kindlist.py"""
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
BASE = os.environ.get('KL_BASE_BIN')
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


T = ['remember a cat is an animal', 'remember a dog is an animal', 'remember a sparrow is a bird',
     'remember a bird is an animal', 'remember a snake is not an animal', 'remember cats are pets']
Q = lambda q: session(T + [q])[0][len(T)]
check('which <plural> do you know lists direct and inherited members (via first hop), not the negated one',
      Q('which animals do you know') == 'i know these animals: a cat, a dog, a sparrow (via a bird) and a bird', Q('which animals do you know'))
check('singular and article inputs use the bounded wording (no "these animal")',
      Q('what animal do you know') == 'i know these kinds of animal: a cat, a dog, a sparrow (via a bird) and a bird' and Q('list the animals') == Q('list animals') and Q('list an animal') == Q('what animal do you know'), (Q('what animal do you know'), Q('list an animal')))
check('what / singular / list / list all / name all / things-are forms give the same list',
      len({Q(x) for x in ['what animals do you know', 'list animals', 'list all animals', 'name all animals', 'which things are animals', 'what things are animals', 'which animals do you know?']}) == 1)
check('plural-taught kind lists plural-taught members', Q('list pets') == 'i know these pets: cats', Q('list pets'))
check('subclass list', Q('list birds') == 'i know these birds: a sparrow', Q('list birds'))
check('unknown kind stays unsupported (no claim about it, no echo)', Q('list fish') == 'i do not understand' and Q('list notes') == 'i do not understand' and Q('name all fish') == 'i do not understand')
rep, mem = session(T + ['list animals', 'forget a dog', 'list animals'])
check('forget removes a member', rep[-1] == 'i know these animals: a cat, a sparrow (via a bird) and a bird', rep[-1])
_, m0 = session(T)
_, m1 = session(T + ['list animals', 'list fish', 'which birds do you know'])
check('listing writes nothing (memory byte-identical)', m0 == m1)
BAD2 = ['list "animals"', 'list animals; forget a cat', 'list forget a cat', 'list a b c d', 'list fish', 'list a cat']
many = ['remember thing%d is a gadget' % i for i in range(23)]
rep, _ = session(many + ['list gadgets'])
check('cap 20 with count of the rest', rep[-1].endswith(' and 3 more') and rep[-1].count('thing') == 20, rep[-1])
# guard: existing commands untouched (the "list" command and "what do you know")
OTH = T + ['list', 'what do you know', 'what do you know about birds', 'which', 'list ', 'what do you know', 'which things', 'what is a bird', 'is a sparrow an animal',
           'does a cat have a tail', 'what animals', 'list about birds']
if BASE:
    a, ma = session(OTH)
    b, mb = session(OTH, BASE)
    check('non-listing lines identical to BASE binary (replies+memory)', a == b and ma == mb, [(x, y) for x, y in zip(a, b) if x != y])
    TL = ['list animals', 'which animals do you know', 'list fish', 'name all pets']
    b, _ = session(T + TL, BASE)
    check('BASE answered every listing line "i do not understand"', all(x == 'i do not understand' for x in b[len(T):]), b)
# edge cases: each listing is compared with the is-a QUESTION verdict for every candidate (same _inherit)
def consistent(teach, kind_q, cands, kind_phrase):
    rep, _ = session(teach + [kind_q] + ['is %s %s' % (c, kind_phrase) for c in cands])
    lst = rep[len(teach)]
    for c, r in zip(cands, rep[len(teach) + 1:]):
        listed = (c + ' ') in (lst + ' ').replace(',', ' ').replace(':', ' ') or (c + ' (via') in lst
        yes = r.startswith('yes:')
        if listed != yes:
            return False, (c, listed, r, lst)
    return True, lst
ok, d = consistent(['remember a sparrow is a bird', 'remember a bird is an animal', 'remember a sparrow is not an animal', 'remember a robin is a bird', 'remember a penguin is a bird', 'remember a penguin is not a bird'],
                   'list animals', ['a sparrow', 'a bird', 'a robin', 'a penguin'], 'an animal')
check('direct negative overrides inherited positive (sparrow not listed; robin via bird listed; negated edge not listed), consistent with is-a answers', ok, d)
ok, d = consistent(['remember a cat is a feline', 'remember a feline is a cat', 'remember a lion is a feline'], 'list felines', ['a cat', 'a lion'], 'a feline')
rep, _ = session(['remember a cat is a feline', 'remember a feline is a cat', 'list felines'])
check('cycle: terminates, consistent with is-a answers for members, and the kind itself is never listed as its own member', ok and 'a feline' not in rep[2].split(':')[1], (d, rep))
rep, _ = session(['remember a sparrow is a bird', 'remember a bird is an animal', 'forget a bird', 'list animals', 'is a sparrow an animal'])
check('deleted intermediate parent: broken chain not listed (same as the is-a answer)', 'sparrow' not in rep[3], rep)
chain = ['remember a n%d is a n%d' % (i, i + 1) for i in range(12)]
ok, d = consistent(chain, 'list n12s', ['a n%d' % i for i in range(12)], 'a n12')
check('depth limit: listing equals the is-a answers on a 12-long chain', ok, d)
rep, _ = session(['remember a cat is an animal', 'remember cats are animals', 'remember a cat is an animal', 'list animals'])
check('plural and singular taught forms are distinct keys, each listed once (no dedup of a cat vs cats), re-teach does not duplicate', rep[3] == 'i know these animals: a cat and cats', rep)
rep, _ = session(['remember a cat is an animal', 'remember puppy means dog', 'remember a dog is an animal', 'list animals'])
check('a paraphrase alias is not a member (documented limit)', rep[3] == 'i know these animals: a cat and a dog', rep)
BAD = ['which things do you know', 'list all', 'list a b c d', 'list "animals"', 'list animals; forget a cat', 'list forget a cat', 'list remember a cat is an animal', 'list animals?!', 'name all', 'what things are', 'which  do you know', 'list note hello', 'list it', 'name all it']
rep, mem = session(T + BAD)
_, mem0 = session(T)
base = session(T + BAD, BASE)[0] if BASE else None
check('quoted, command-like, empty, over-long or unmatched-odd inputs are not listing requests', all(not r.startswith('i know these') for r in rep[len(T):]), list(zip(BAD, rep[len(T):])))
check('such inputs write nothing (memory identical)', mem == mem0)
if BASE:
    check('those inputs equal BASE except lines that matched a taught kind', all(a == b or (x.startswith('list') or x.startswith('which') or x.startswith('what')) for a, b, x in zip(rep[len(T):], base[len(T):], BAD)), list(zip(BAD, rep[len(T):], base[len(T):])))
# forget exact canonical keys vs article variants: listing must follow what was actually deleted
for fq in ['forget cat', 'forget a cat', 'forget the cat', 'forget an animal']:
    rep, _ = session(T + [fq, 'list animals', 'is a cat an animal'])
    n = len(T)
    inl = 'a cat' in rep[n + 1].split(':')[-1] if rep[n + 1].startswith('i know') else False
    check('after "%s" -> %r: listing agrees with the is-a answer for a cat (listed=%s)' % (fq, rep[n], inl), inl == rep[n + 2].startswith('yes:'), rep[n:])
check('list Animals (case) lists like list animals', Q('list Animals') == Q('list animals'))
for bad in ['list animals please', 'list animals now', 'which "animals" do you know', 'which notes do you know', 'which animals do you know about', 'list animals and plants']:
    check('abstains: %r' % bad, Q(bad) == 'i do not understand', Q(bad))
rep, _ = session(['remember a mule is an animal', 'remember a mule is not an animal', 'remember a cow is an animal', 'list animals'])
check('contradiction (taught both, same distance) is not listed; the clean member is', rep[3] == 'i know these animals: a cow', rep)
rep, _ = session(T + ['list animals', 'what about it', 'what else', 'it'])
b, _ = session(T + ['what about it', 'what else', 'it'])
check('no pending/referent state change from a listing', rep[len(T) + 1:] == b[len(T):], (rep, b))
rep, _ = session(['remember a cat is an animal', 'remember a dog is an animal', 'list animals', 'forget a cat', 'forget a dog', 'list animals', 'what animal do you know'])
check('after forgetting every supporting edge the kind is no longer grounded: abstains', rep[2].startswith('i know these') and rep[5] == 'i do not understand' and rep[6] == 'i do not understand', rep)
rep, _ = session(['remember a cat is an animal', 'remember cats are animals', 'remember the cat is an animal', 'list animals', 'forget a cat', 'list animals'])
check('article/plural variants are separate stored keys, never merged or deleted together; forgetting one leaves the others', rep[3].count('cat') == 3 and 'a cat' not in rep[5] and 'cats' in rep[5], rep)
check('wording says what is known, not "all": every reply starts "i know these"', Q('list animals').startswith('i know these'))
rep, _ = session(['remember a dog is an animal', 'remember a dog is not an animal', 'remember dog is a pet', 'remember a cow is an animal', 'list animals'])
check('direct contradiction on the same spelling excluded (cow only)', rep[4] == 'i know these animals: a cow', rep)
rep, _ = session(['remember dogs are an animal', 'remember dogs are not animals', 'remember a cow is an animal', 'list animals', 'list animal', 'is dogs an animal', 'is dogs animals'])
check('positive on "an animal", taught negative on "animals" (different spellings): subject excluded, not silently listed (the two is-a questions disagree, which is why it abstains)', rep[3] == 'i know these animals: a cow' and rep[4] == 'i know these kinds of animal: a cow', rep)
for plural, sing in [('movies', 'a movie'), ('categories', 'a category'), ('caves', 'a cave')]:
    rep, _ = session(['remember x1 is ' + sing, 'list ' + plural])
    check('regular plural: list %s finds taught %r' % (plural, sing), rep[1] == 'i know these %s: x1' % plural, rep)
for plural, sing in [('boxes', 'a box'), ('houses', 'a house'), ('classes', 'a class'), ('buses', 'a bus'), ('axes', 'an axis'), ('news', 'a new'), ('series', 'a sery'), ('species', 'a specie'), ('lens', 'a len'), ('glass', 'a glas')]:
    rep, _ = session(['remember x1 is ' + sing, 'list ' + plural])
    check('exact-only (no fold): list %s does not reach taught %r' % (plural, sing), rep[1] == 'i do not understand', rep)
for q, st in [('new', 'a news'), ('species', 'a species'), ('series', 'a series'), ('lens', 'a lens'), ('axes', 'an axes'), ('glass', 'a glass')]:
    rep, _ = session(['remember x1 is ' + st, 'list ' + q])
    check('exact spelling still lists: list %s with taught %r' % (q, st), (q == 'new' and rep[1] == 'i do not understand') or (q != 'new' and rep[1] == 'i know these kinds of %s: x1' % q), rep)
# ambiguous folds: morphology candidates are not proven synonyms
rep, _ = session(['remember p1 is an axe', 'remember p2 is an ax', 'list axes'])
check('axes is exact-only: neither "an axe" nor "an ax" is reached', rep[2] == 'i do not understand', rep)
rep, _ = session(['remember p1 is an axe', 'list axe'])
check('singular x ending in e: plural candidate axes only', rep[1] == 'i know these kinds of axe: p1', rep)
rep, _ = session(['remember p1 is a thing1s', 'remember p2 is a thing1', 'list thing1s'])
check('regular pair both taught as separate keys: both reached, keys stay separate (plural query)', rep[2].startswith('i know these thing1s: p'), rep)
rep, _ = session(['remember paris is a city', 'remember lens is a city', 'list cities', 'list city'])
check('proper-name-like subjects ending in s are listed under their exact stored key', rep[2] == 'i know these cities: paris and lens' and rep[3] == 'i know these kinds of city: paris and lens', rep)
rep, _ = session(['remember p1 is a movie', 'remember p2 is a movy', 'list movies'])
check('-ies is ambiguous (y vs ie): both spellings taught -> abstain, neither merged', rep[2] == 'i do not understand', rep)
# session side effects: referent state after a listing is the same as without it
SEQ = T + ['what is a cat', 'list animals', 'what else', 'what about it']
SEQ0 = T + ['what is a cat', 'what else', 'what about it']
a, _ = session(SEQ); b, _ = session(SEQ0)
check('listing does not change topic/referent state (follow-ups identical to the sequence without it)', a[len(T) + 2:] == b[len(T) + 1:], (a, b))
PAR = [T + ['which animals do you know', 'list pets', 'list fish', 'forget a dog', 'list animals'], OTH, many + ['list gadgets'],
       T + ['list the animals', 'what animals do you know about', 'list an animal', 'what animal do you know'], T + BAD2]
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
