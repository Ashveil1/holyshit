#!/usr/bin/env python3
"""L1.1 lexicon provenance: core.holy block == JSON, license record present."""
import hashlib, json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import importlib.util
spec = importlib.util.spec_from_file_location('gen', ROOT / 'scripts/gen-lexth.py')
gen = importlib.util.module_from_spec(spec); spec.loader.exec_module(gen)
d = json.loads((ROOT / 'agent/lexth-carriers-v1.json').read_text(encoding='utf-8'))
core = (ROOT / 'agent/core.holy').read_text(encoding='utf-8')
fails = 0
def check(ok, msg):
    global fails
    print(('ok   ' if ok else 'FAIL ') + msg)
    fails += 0 if ok else 1
check(gen.holy_block(d) in core, 'core.holy carrier block equals agent/lexth-carriers-v1.json')
check(d['license'] == 'CC0-1.0' and len(d['source_sha256']) == 64, 'lexicon record names CC0-1.0 and source sha256')
lic = (ROOT / 'docs/agent/third-party/pythainlp-corpus-license.md').read_text(encoding='utf-8')
check('words_th.txt' in lic and 'Creative Commons Zero 1.0' in lic, 'license text for words_th.txt (CC0 1.0) is vendored')
check(all(r in d['carriers'] and len(d['carriers'][r]) > 0 for r in d['relations']), 'every relation word has carriers')
print('%d failures' % fails); sys.exit(1 if fails else 0)
