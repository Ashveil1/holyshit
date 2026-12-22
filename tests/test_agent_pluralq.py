#!/usr/bin/env python3
"""PLURAL-Q: 'are X Y' questions against the plural teach forms, and copula
glue for values that already carry their own predicate. AI-authored fixtures,
NOT human validation. Oracle parity is consistency evidence only.
Run: python3 tests/test_agent_pluralq.py"""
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
_src = (ROOT / 'tests' / 'test_agent_core.py').read_text(encoding='utf-8')
_ns = {'__file__': str(ROOT / 'tests' / 'test_agent_core.py'), '__name__': 'oracle_only'}
exec(compile(_src[:_src.index('\nrng = random.Random(')], 'oracle', 'exec'), _ns)
Oracle = _ns['Oracle']


def session(lines):
    d = tempfile.mkdtemp(dir=tmp)
    p = subprocess.run([exe], input='\n'.join(lines + ['quit']) + '\n', cwd=d, env=dict(os.environ, HS_AGENT_STATE_DIR=str(d)), capture_output=True,
                       text=True, timeout=120)
    return p.stdout.split('\n')[1:1 + len(lines)]


def conv(lines):
    o = Oracle()
    return [o.respond(l) for l in lines]


A = ['remember robots are machines', 'are robots machines', 'what is robots']
out = session(A)
check('plural is-a question answers from the taught fact',
      out[1] == 'yes: robots are machines (taught)', out)
check('recall does not double the copula', out[2] == 'i know robots are machines', out)
check('oracle parity A', conv(A) == out, (conv(A), out))

B = ['remember robots are not machines', 'are robots machines']
out = session(B)
check('plural negative answers no', out[1] == 'no: robots are not machines (taught)', out)
check('oracle parity B', conv(B) == out, (conv(B), out))

C = ['are bananas fruit']
out = session(C)
check('unknown plural stays open-world honest', out[0] == 'not that i know', out)
check('oracle parity C', conv(C) == out, (conv(C), out))

D = ['remember a crow has a wing', 'what is a crow']
out = session(D)
check('has-value recall keeps the taught predicate', out[1] == 'i know a crow has a wing', out)
check('oracle parity D', conv(D) == out, (conv(D), out))

E = ['จำไว้ว่า นกฮูก มี ปีก', 'นกฮูก คือ อะไร']
out = session(E)
check('thai has-value recall keeps the taught predicate', out[1] == 'รู้ครับ นกฮูก มี ปีก', out)
check('oracle parity E', conv(E) == out, (conv(E), out))

F = ['remember a crow is a bird', 'is a crow a bird', 'what is a crow']
out = session(F)
check('singular is-a question unchanged', out[1] == 'yes: a crow is a bird', out)
check('oracle parity F', conv(F) == out, (conv(F), out))

print('FAIL' if fails else 'PASS')
sys.exit(1 if fails else 0)
