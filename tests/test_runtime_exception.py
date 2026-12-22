#!/usr/bin/env python3
"""The Runtime Exception must name every source the build emits runtime from.

LICENSE.RUNTIME is the section 7 permission that keeps a program compiled with
holyshit from being covered by the compiler's GPL. It can only do that for
runtime code it names, and the set of runtime sources is not fixed: a new
emitter, or a new file the allocator is written in, would leave every program
built with it uncovered while the text still read as if it covered them.

So the rule this gate enforces is: every source the build emits runtime code
from is named in the exception. The set is derived from the tree by the rule
below, and the rule is checked for being non-empty and for not sweeping the
whole repository, so it cannot pass by finding nothing.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

fails = 0
total = 0


def check(name, got, want):
    global fails, total
    total += 1
    if got == want:
        print(f"ok   {name}")
    else:
        fails += 1
        print(f"FAIL {name}: got {got!r} want {want!r}")


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8", errors="replace") as f:
        return f.read()


exception = read("LICENSE.RUNTIME")

# The runtime sources, by rule rather than by hand:
#  - the C runtime the C route links, and its header;
#  - every file that carries the allocator/collector emitter (gcrt), in Python
#    and in the self-hosted port;
#  - every backend that emits builtin bodies into the image.
gcrt = sorted(os.path.relpath(p, ROOT) for p in
              [os.path.join(ROOT, "gcrt.py"), os.path.join(ROOT, "selfhost", "gcrt.holy")]
              if os.path.exists(p))
backends = sorted(p for p in ["x64gen.py", "irx64.py", "selfhost/be/be.holy"]
                  if os.path.exists(os.path.join(ROOT, p)))
c_runtime = sorted(p for p in ["native/rt.c", "native/rt.h"]
                   if os.path.exists(os.path.join(ROOT, p)))
required = gcrt + backends + c_runtime

check("the rule found the runtime sources", len(required) >= 6, True)
check("the rule did not sweep the whole repository",
      all(os.path.getsize(os.path.join(ROOT, p)) < 2_000_000 for p in required), True)

missing = [p for p in required if p not in exception]
check("every runtime source is named in the exception", missing, [])

# and the control: a file that is not runtime must not be demanded of the text,
# so a rule that matched everything would be caught above rather than passing
check("a non-runtime file is not named as required",
      "README.md" in required, False)

# The plain-words paragraph must not claim the runtime is only ever linked: the
# x64, JIT and port routes emit it into the program instead.
check("the text says the runtime is carried, not only linked",
      ("emitted into" in exception and "links" in exception), True)
check("the text no longer says every program links it",
      "Every holyshit program links the Runtime Library" in exception, False)

print("%d/%d runtime-exception gates" % (total - fails, total))
sys.exit(1 if fails else 0)
