#!/usr/bin/env python3
"""RI reverse is-in listing ('list things in X', 'which things are in X', 'what things are in X') through the real native
repl and the Python Oracle. AI-authored fixtures, NOT human validation. Lists subjects whose existing is-in chain reaches X.
Oracle parity and cross-checks against the existing 'is X in Y' answer are consistency evidence from the same algorithm,
not independent semantic validation. RI_BASE_BIN names a repl built from the base commit.
Run: python3 tests/test_agent_relin.py"""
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
BASE = os.environ.get('RI_BASE_BIN')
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


G = ['remember paris is in france', 'remember lyon is in france', 'remember france is in europe']
rep = Q(*G, 'list things in france', 'which things are in europe', 'what things are in europe', 'list things in a europe')
check('direct, chained (via first hop), all three forms, article-stripped object',
      rep[3] == 'taught things in france: paris and lyon'
      and rep[4] == rep[5] == 'taught things in europe: paris (via france), lyon (via france) and france'
      and rep[6] == 'taught things in a europe: paris (via france), lyon (via france) and france', rep[3:])
ask = Q(*G, 'is paris in europe', 'is lyon in france', 'is europe in france')
check('cross-check with the existing is-X-in-Y answers', ask[3].startswith('yes') and ask[4].startswith('yes') and not ask[5].startswith('yes'), ask[3:])
rep = Q(*G, 'list things in asia', 'list things in', 'list things in  ', 'which things are in', 'list animals', 'what is in france')
check('unknown object and degenerate forms stay not understood; "what is in X" keeps its existing reply',
      rep[3] == 'i do not understand' and rep[4] == 'i do not understand' and rep[5] == 'i do not understand' and rep[6] == 'i do not understand'
      and rep[8].startswith('i was never taught in france'), rep[3:])
for hops in (8, 9):
    ch = ['remember d%d is in d%d' % (i, i + 1) for i in range(hops)]
    rep = Q(*(ch + ['list things in d%d' % hops, 'is d0 in d%d' % hops]))
    listed = 'd0 (via' in rep[len(ch)]
    check('depth %d hops: d0 listed == existing question says yes (listed=%s)' % (hops, listed), listed == rep[len(ch) + 1].startswith('yes'), rep[len(ch):])
rep = Q('remember a is in b', 'remember b is in a', 'list things in a', 'is a in a')
check('cycle terminates and agrees with the existing question', rep[2].startswith('taught things in a:') and rep[3].startswith('yes'), rep[2:])
rep = Q(*G, 'forget lyon', 'list things in france', 'forget france', 'list things in europe', 'list things in france')
check('forget removes the subject; a forgotten middle node drops its descendants from the parent',
      rep[4] == 'taught things in france: paris' and rep[6] == 'i do not understand' and rep[7] == 'taught things in france: paris', rep[3:])
many = ['remember t%d is in box' % i for i in range(23)]
rep = Q(*(many + ['list things in box']))
check('cap 20 then ", and 3 more"', rep[-1].endswith(', and 3 more') and rep[-1].count('t') >= 20 and ' and t' not in rep[-1].replace(', and 3 more', ''), rep[-1])
rep = Q('remember a cat is an animal', 'remember a cat has a tail', 'remember paris is in france', 'list animals', 'which animals do you know', 'list things in "forget paris"', 'list things in france')
check('other forms unchanged (KL), quoted object inert, nothing forgotten', rep[3].startswith('i know these animals') and rep[5] == 'i do not understand' and rep[6] == 'taught things in france: paris', rep[3:])
_, m0 = session(G)
_, m1 = session(G + ['list things in france', 'list things in europe', 'list things in nowhere'])
check('query leaves memory byte-identical', m0 == m1)
if BASE:
    OTH = G + ['what is paris', 'is paris in europe', 'where is paris', 'what is in france', 'list animals', 'list things', 'hello']
    a, ma = session(OTH); bb, mb = session(OTH, BASE)
    check('non-ri lines identical to BASE binary (replies+memory)', a == bb and ma == mb, [(x, y) for x, y in zip(a, bb) if x != y])
    bb, _ = session(G + ['list things in france', 'which things are in europe'], BASE)
    check('BASE answered both ri lines "i do not understand"', all(x == 'i do not understand' for x in bb[len(G):]), bb[len(G):])
PAR = [G + ['list things in france', 'list things in europe', 'which things are in europe', 'what things are in europe'], many + ['list things in box'],
       ['remember a is in b', 'remember b is in a', 'list things in a'], ['remember d0 is in d1', 'remember d1 is in d2', 'list things in d2', 'list things in d1'],
       G + ['forget lyon', 'list things in europe', 'list things in nowhere', 'list things in']]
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
