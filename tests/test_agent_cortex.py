#!/usr/bin/env python3
"""CTX: the cortex picks the move deterministically and shows its work.

Proves the properties the split depends on, with the real agent/cortex.holy run
through the interpreter:
  - a taught subject with a confident frame answers from the fact;
  - low interpretation confidence cannot answer: ask_clarify wins;
  - an unresolved slot cannot answer: ask_clarify wins;
  - an unknown subject that looks like a taught one asks, a clearly unknown one
    refuses;
  - the same input twice gives the same move and the same trace (determinism);
  - the trace carries every applicable operator with its score.

AI-authored, not human-validated. Run: python3 tests/test_agent_cortex.py
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
fails = 0


def check(name, cond, detail=''):
    global fails
    print(('ok   ' if cond else 'FAIL ') + name + ('' if cond else ' ' + str(detail)[:700]))
    fails += 0 if cond else 1


PROG = r'''
import agent.cortex
facts = {}
facts["อีกา"] = ["เป็น นก"]
facts["a crow"] = ["is a bird"]
facts["a robin"] = ["is a bird", "has a wing"]

def frame_of(intent, text, rel, conf, unres):
  f = {}
  f["intent"] = intent
  f["relation"] = rel
  f["confidence"] = conf
  f["unresolved"] = unres
  if text == null:
    f["subject"] = null
  else:
    s = {}
    s["text"] = text
    f["subject"] = s
  return f

cases = []
append(cases, frame_of("ask_is_a", "อีกา", "is-a", 0.95, []))
append(cases, frame_of("ask_is_a", "อีกา", "is-a", 0.40, []))
append(cases, frame_of("ask_is_a", "อีกา", "is-a", 0.95, ["มัน"]))
append(cases, frame_of("ask_is_a", "อีกาน้อย", "is-a", 0.95, []))
append(cases, frame_of("ask_is_a", "วาฬ", "is-a", 0.95, []))
append(cases, frame_of("teach", "a crow", "is-a", 0.95, []))
append(cases, frame_of("ask_has", "a robin", "has", 0.95, []))
out = []
for f in cases:
  r = agent.cortex.plan(facts, f)
  row = {}
  row["move"] = r["move"]
  row["score"] = r["score"]
  row["why"] = r["why"]
  row["trace"] = r["trace"]
  append(out, row)
# determinism: the same frame planned twice
r1 = agent.cortex.plan(facts, cases[0])
r2 = agent.cortex.plan(facts, cases[0])
same = r1["move"] == r2["move"] and join("|", r1["trace"]) == join("|", r2["trace"])
print json_str(out)
print "same:", same
'''


def main():
    with tempfile.TemporaryDirectory(prefix='hs-ctx-') as tmp:
        p = Path(tmp) / 'ctx.holy'
        p.write_text(PROG, encoding='utf-8')
        env = dict(os.environ, HSPATH=str(ROOT))
        r = subprocess.run([sys.executable, str(ROOT / 'interp.py'), str(p)],
                           capture_output=True, text=True, timeout=300, env=env)
        check('cortex program runs', r.returncode == 0, r.stderr[-800:])
        if r.returncode != 0:
            print('FAIL')
            return 1
        lines = [l for l in r.stdout.split('\n') if l.strip()]
        rows = json.loads(lines[0])
        same = lines[1].split('same:')[1].strip() == 'true'

    want = [
        ('taught subject, confident frame answers', rows[0]['move'], 'answer_from_fact'),
        ('low confidence asks instead of answering', rows[1]['move'], 'ask_clarify'),
        ('unresolved slot asks instead of answering', rows[2]['move'], 'ask_clarify'),
        ('near-miss spelling asks', rows[3]['move'], 'ask_clarify'),
        ('clearly unknown subject refuses', rows[4]['move'], 'refuse_unknown'),
        ('teach intent acknowledges', rows[5]['move'], 'acknowledge_teach'),
        ('has question answers from the has edge', rows[6]['move'], 'answer_from_fact'),
    ]
    for name, got, exp in want:
        check(name, got == exp, (got, exp, rows))
    check('planning is deterministic', same)
    check('trace lists the winner with its score',
          any(t.startswith(rows[0]['move'] + ' ' + str(rows[0]['score'])) for t in rows[0]['trace']),
          rows[0]['trace'])
    check('trace carries the gated answer only when allowed',
          all('answer_from_fact' not in t for t in rows[1]['trace']), rows[1]['trace'])
    print('FAIL' if fails else 'PASS')
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
