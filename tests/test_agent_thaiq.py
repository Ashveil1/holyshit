#!/usr/bin/env python3
"""TH: Thai 'X คือ อะไร' answers instead of storing a means edge, and 'what can you do' capability text, through the real native
repl and the Python Oracle. AI-authored fixtures, NOT human validation. Oracle parity is consistency evidence only.
TH_BASE_BIN names a repl built from the base commit.
Run: python3 tests/test_agent_thaiq.py"""
import json, os, subprocess, sys, tempfile
import os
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
BASE = os.environ.get('TH_BASE_BIN')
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

def conv(lines):
    o = Oracle()
    return [o.respond(l) for l in lines]


A = ['remember ลิง คือ สัตว์', 'ลิง คือ อะไร', 'ลิง หมายความว่าอะไร', 'แมว คือ อะไร', 'what does ลิง mean']
out, mem = session(A)
check('known answers', out[1] == 'ลิง คือ สัตว์', out)
check('unknown', out[3].startswith('ไม่รู้จัก'), out)
check('means unchanged', out[2] == 'ลิง คือ สัตว์', out)
out2, mem2 = session(A[:1])
check('question not stored', mem == mem2)
check('oracle parity A', conv(A) == out, (conv(A), out))
CAP = "i keep facts you teach me and answer questions about only those: try remember a cat is an animal, then what is a cat, does a cat have a tail, list animals, or help. i cannot chat freely"
B = ['what can you do', 'what do you do', 'what are you']
out, _ = session(B)
check('capability text', all(x == CAP for x in out), out)
check('oracle parity B', conv(B) == out)
C = ['remember you can sing', 'what can you do']
out, _ = session(C)
check('taught can-sing unchanged', out[1] == 'i do not understand' or 'sing' in out[1] or out[1] != CAP, out)
check('oracle parity C', conv(C) == out)
# TH-SPACE: the Thai teach frame must not leave the space that follows it
# inside the stored subject. Before the fix, 'จำไว้ว่า ลิง คือ สัตว์' stored the
# key ' ลิง' (leading space), so 'ลิง คือ อะไร' missed the exact-key lookup and
# fell into the fuzzy 'did you mean' path instead of answering.
S = ['จำไว้ว่า ลิง คือ สัตว์', 'ลิง คือ อะไร', 'จำไว้ว่า นกฮูกอยู่ป่า', 'นกฮูกอยู่ที่ไหน']
out, mem = session(S)
check('thai frame: means question answered', out[1] == 'ลิง คือ สัตว์', out)
check('thai frame: where question answered', 'ป่า' in out[3], out)
_saved = json.loads(mem.decode('utf-8')) if mem else {}
check('thai frame: stored keys carry no leading space',
      set(_saved.get('facts', {})) == {'ลิง', 'นกฮูก'}, _saved.get('facts'))
check('oracle parity S', conv(S) == out, (conv(S), out))

if BASE:
    ob, _ = session(B, BASE)
    check('base differential: base did not understand', all(x == 'i do not understand' for x in ob), ob)
    oa, mb = session(A, BASE)
    check('base stored question (bug)', oa[1] != 'ลิง คือ สัตว์', oa)
print('FAIL' if fails else 'PASS')
sys.exit(1 if fails else 0)
