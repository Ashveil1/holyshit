#!/usr/bin/env python3
"""Builtin-name sync gate: every parser and the C emitter must carry exactly the
reference interpreter's BUILTINS.

Two lists have to agree with interp.BUILTINS, and for two different reasons.
selfhost/parselib.holy decides which names are reserved, so a struct named
after a builtin is rejected identically by both parsers. hs.py's set decides
which names the C emitter lowers to a runtime call `b_<name>` instead of
treating as a variable, so a builtin missing there is not a missing feature:
the program compiles, and then dies at run time with "unknown variable" on the
gcc route alone. That is exactly how exit(code) was lost - it worked on the
interpreter, the IR, x64, the JIT and the self-hosted port, and on the C route
it was an unknown variable that a try block could even catch.

Equality, not inclusion: a name in one list and not another is the bug."""
import os
import re
import sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import interp

src = open(os.path.join(ROOT, "selfhost/parselib.holy"), encoding="utf-8").read()
m = re.search(r'BUILTINS = \[(.*?)\]', src, re.S)
assert m, "parselib.holy BUILTINS list not found"
parselib = set(re.findall(r'"([a-z_0-9]+)"', m.group(1)))
reference = set(interp.BUILTINS)
missing = sorted(reference - parselib)
extra = sorted(parselib - reference)
assert not missing and not extra, f"parselib BUILTINS out of sync: missing={missing} extra={extra}"
print(f"ok   parselib BUILTINS == interp.BUILTINS ({len(reference)} names, strict equality)")

import hs
emitter = set(hs.BUILTINS)
missing = sorted(reference - emitter)
extra = sorted(emitter - reference)
assert not missing and not extra, (
    "hs.py BUILTINS out of sync with interp.BUILTINS: "
    f"missing={missing} extra={extra} - a builtin missing here is lowered as a "
    "variable and dies with \"unknown variable\" on the C route only")
print(f"ok   hs.py BUILTINS == interp.BUILTINS ({len(reference)} names, strict equality)")
print(f"2/2 builtin-name lists agree with the interpreter")
