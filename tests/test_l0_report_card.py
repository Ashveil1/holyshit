#!/usr/bin/env python3
"""L0 harness self-checks (no binary needed): reply classifier, split
determinism, pinned-file hashes, held-out leakage. AI-authored data."""
import importlib.util, json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('l0', ROOT / 'scripts/l0-report-card.py')
l0 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(l0)
fails = 0


def check(name, ok):
    global fails
    print(('ok   ' if ok else 'FAIL ') + name)
    fails += 0 if ok else 1


rc = l0.reply_class
check('unparsed', rc('ไม่เข้าใจครับ') == ('unparsed', 'unparsed'))
check('contradiction', rc('ขัดกับที่สอนไว้ครับ x') == ('contradicted', 'answer'))
check('abstain', rc('ไม่เคยถูกสอนครับ x') == ('unknown', 'abstain'))
check('clarify', rc('หมายถึง a, b ใช่ไหมครับ?') == ('ambiguous', 'clarify'))
check('answer', rc('รู้ครับ x คือ y') == ('supported', 'answer'))
check('ack', rc('จำไว้แล้วครับ x') == ('*', 'acknowledge'))
check('known-restate is an acknowledge', rc('รู้อยู่แล้วครับ x') == ('supported', 'acknowledge'))
check('splits are sha256-parity', l0.check_splits()['split_mismatches'] == [])
pinned = json.loads((ROOT / 'tests/l0/l0-manifest.json').read_text())['sha256']
check('pinned/frozen hashes match', all(l0.sha(p) == h for p, h in pinned.items()))
lk = l0.leakage()
check('no held-out verbatim leakage', lk['verbatim_hits'] == [])
check('no held-out entity leakage', lk['entity_hits'] == [])
print('%d failures' % fails)
sys.exit(1 if fails else 0)
