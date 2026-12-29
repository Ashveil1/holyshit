#!/usr/bin/env python3
"""Pinned native seed equals source and repeats the native fixed point."""
from pathlib import Path
import hashlib
import re
import subprocess
import sys
import tempfile
ROOT=Path(__file__).resolve().parent.parent

# The seed's identity lives in three places and nothing made them agree, so they
# drifted: SHA256SUMS pinned the binary while bootstrap/README.md carried an
# older hash on its SHA256 line and a third number in its size sentence. Check
# them here, where the seed is already the subject, so a regeneration that
# updates one of the three fails the gate instead of shipping a disagreement.
seed = ROOT/'bootstrap/hs-hosted-x86_64'
digest = hashlib.sha256(seed.read_bytes()).hexdigest()
size = seed.stat().st_size

sums = (ROOT/'bootstrap/SHA256SUMS').read_text(encoding='utf-8').split()
assert sums[1] == 'hs-hosted-x86_64', ('SHA256SUMS names', sums[1])
assert sums[0] == digest, ('SHA256SUMS pins', sums[0], 'binary is', digest)

readme = (ROOT/'bootstrap/README.md').read_text(encoding='utf-8')
m = re.search(r'SHA256: `([0-9a-f]{64})`', readme)
assert m, 'README.md has no SHA256 line'
assert m.group(1) == digest, ('README.md SHA256', m.group(1), 'binary is', digest)
m = re.search(r'x86-64 only, ([\d,]+) bytes', readme)
assert m, 'README.md has no size sentence'
assert int(m.group(1).replace(',', '')) == size, ('README.md size', m.group(1), 'binary is', size)
print('1/3 seed identity agrees across SHA256SUMS, README.md and the binary', flush=True)

with tempfile.TemporaryDirectory() as d:
    subprocess.run([sys.executable,str(ROOT/'scripts/verify-hosted-seed.py'),str(ROOT/'bootstrap/hs-hosted-x86_64')],check=True,timeout=600)
    subprocess.run(['sh',str(ROOT/'scripts/bootstrap-seed.sh'),d],check=True,timeout=1200)
print('3/3 hosted seed audit and Python-free bootstrap gates')
