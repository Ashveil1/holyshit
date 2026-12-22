"""Regression: a Thai statement or question whose subject is a wh-word
(ใคร / อะไร) is a question, never a teachable fact. Known facts are answered
by the who-frame, unknown ones are not taught, and the fact store is never
written. Oracle and hosted interpreter route (agent/repl.holy) must agree.
Expectations match current R8 behavior. AI-authored / not human-validated.
Fresh inputs, separate from the frozen eval corpus."""
import subprocess, sys, tempfile
import os
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent

def _load_oracle():
    # test_agent_core runs the whole suite at import, so exec only its
    # definitions: everything before the first suite driver (make_session).
    src = (ROOT / 'tests' / 'test_agent_core.py').read_text(encoding='utf-8')
    cut = src.index('\ndef make_session')
    ns = {'__file__': str(ROOT / 'tests' / 'test_agent_core.py'), '__name__': 'oracle_defs'}
    exec(compile(src[:cut], 'test_agent_core.py', 'exec'), ns)
    return ns['Oracle']
Oracle = _load_oracle()

TEACH = ['จำไว้ว่าคุณตาเป็นปู่ของผม', 'จำไว้ว่าคุณป้าอยู่ที่เชียงราย']
CASES = ['ใครเป็นปู่ของผม', 'ใครอยู่ที่เชียงราย', 'อะไรเป็นปู่ของผม', 'ใครเป็นลุงของผม']
TEACH_ACK = ('จำ', 'เข้าใจแล้ว', 'ok')

def oracle_run():
    o = Oracle()
    for t in TEACH:
        o.respond(t)
    before = (dict(o.facts), list(o.order))
    out = [o.respond(c) for c in CASES]
    return out, before == (dict(o.facts), list(o.order))

def repl_run():
    with tempfile.TemporaryDirectory() as d:
        # modules resolve from cwd; the repl writes agent-memory.json to cwd
        for name in ('agent', 'std'):
            if (ROOT / name).exists():
                (Path(d) / name).symlink_to(ROOT / name)
        r = subprocess.run([sys.executable, str(ROOT / 'interp.py'), str(ROOT / 'agent' / 'repl.holy')],
                           input='\n'.join(TEACH + CASES + ['quit']) + '\n',
                           capture_output=True, text=True, cwd=d, env=dict(os.environ, HS_AGENT_STATE_DIR=str(d)), timeout=120)
    assert r.returncode == 0, r.stderr[-500:]
    out = r.stdout.split('\n')[1:][len(TEACH):len(TEACH) + len(CASES)]
    assert len(out) == len(CASES), ('repl produced no replies', r.stdout[-300:], r.stderr[-300:])
    return out

def main():
    oo, frozen = oracle_run()
    ro = repl_run()
    assert frozen, 'oracle fact store changed on a wh-subject question'
    assert len(oo) == len(ro) == len(CASES), ('reply count', len(oo), len(ro), len(CASES))
    for c, a, b in zip(CASES, oo, ro):
        assert a.strip() and b.strip(), ('empty reply', c)
        assert a == b, ('oracle/repl mismatch', c, a, b)
        assert not a.startswith(TEACH_ACK), ('wh-subject taught as fact', c, a)
    assert 'คุณตา' in oo[0], ('known fact not answered', oo[0])
    print('ok wh-subject inputs: known fact answered, nothing taught, no fact written (oracle == hosted interpreter),', len(CASES), 'cases')

if __name__ == '__main__':
    main()
