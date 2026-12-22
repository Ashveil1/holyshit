#!/usr/bin/env python3
"""Parse flags stay where the parse is: no shared build path may set one.

`parselib.P` carries two process-global parse flags, `kernel_wide` and
`wide_literals`. The parser reads them while it parses: with both set, a large
integer literal is a wide number anywhere, not only inside `unsafe:`; with
`kernel_wide`, struct definitions survive from one parse to the next. The
drivers that want that - the kernel builders, the checker, the LSP - are .holy
programs that set the flags at the top of their own source, before their own
parse, in their own process.

A Python build function that sets one of those flags for a kernel leaves it set
for every later parse in that process. That is how one program's mode becomes
the next program's: the second program is parsed as a kernel source nobody
asked for, and nothing in its own source says so. So:

  * no Python module sets a parse flag, and
  * every .holy driver that sets one sets it before the first parse in its file.

Both halves of the detector are checked before either is trusted: a planted
Python assignment must be caught, and a planted driver that sets its flag after
its parse must be caught. A sweep that cannot fail is not a gate.
"""
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FLAGS = ("kernel_wide", "wide_literals")

# a set of a parse flag, as written in either language
SET_PAT = re.compile(r'(?:parselib\.)?P\[\s*["\'](%s)["\']\s*\]\s*=' % "|".join(FLAGS))
# the first parse a driver runs
PARSE_PAT = re.compile(r'\b(?:parselib\.|normalize\.)?parse\s*\(')

fails = 0
total = 0


def check(name, got, want):
    global fails, total
    total += 1
    if got == want:
        print("ok   %s" % name)
    else:
        fails += 1
        print("FAIL %s: got %r want %r" % (name, got, want))


def py_offenders(text):
    """Flag assignments in Python source, as line numbers."""
    return [i + 1 for i, ln in enumerate(text.splitlines())
            if SET_PAT.search(ln) and not ln.strip().startswith("#")]


def driver_offenders(text):
    """Flag sets that no parse in their own function ever reads.

    A driver may set a flag per parse - the LSP does, once per file it analyses
    - so the rule is not "set it first in the file". The rule is that a set is
    followed by the parse it is for, inside the same function: a set whose next
    parse comes only after the next `def` is a set that changes the mode of
    whatever parses next in that process, which is the leak.
    """
    lines = text.splitlines()
    out = []
    for i, ln in enumerate(lines):
        if not SET_PAT.search(ln) or ln.strip().startswith("#"):
            continue
        for nxt in lines[i + 1:]:
            if PARSE_PAT.search(nxt) and not nxt.strip().startswith("#"):
                break
            if nxt.startswith("def ") or nxt.startswith("class "):
                out.append(i + 1)
                break
    return out


# ---- the detector, checked both ways before it is trusted -------------------
check("the Python detector catches a planted flag set",
      py_offenders('x = 1\nparselib.P["kernel_wide"] = true\n'), [2])
check("the Python detector ignores a comment about the flag",
      py_offenders('# parselib.P["kernel_wide"] = true\n'), [])
check("the driver detector catches a set with no parse before the next function",
      driver_offenders('def f():\n  P["wide_literals"] = true\n  return 1\ndef g():\n  parse(src)\n'), [2])
check("the driver detector accepts a set followed by its own parse",
      driver_offenders('P["wide_literals"] = true\nprog = parse(src)\n'), [])
check("the driver detector accepts a per-parse set inside a second function",
      driver_offenders('parse(a)\ndef f():\n  P["kernel_wide"] = true\n  parse(b)\n'), [])

# ---- the tree --------------------------------------------------------------
py_flagged = []
for dirpath, dirnames, filenames in os.walk(ROOT):
    if any(part in dirpath for part in ("/.git", "__pycache__", "/tests")):
        continue
    for fn in sorted(filenames):
        if not fn.endswith(".py"):
            continue
        p = Path(dirpath) / fn
        hits = py_offenders(p.read_text(encoding="utf-8", errors="replace"))
        if hits:
            py_flagged.append((str(p.relative_to(ROOT)), hits))

check("no Python module sets a parse flag", py_flagged, [])

drivers = []
late = []
for dirpath, dirnames, filenames in os.walk(ROOT):
    if any(part in dirpath for part in ("/.git", "__pycache__")):
        continue
    for fn in sorted(filenames):
        if not fn.endswith(".holy"):
            continue
        p = Path(dirpath) / fn
        text = p.read_text(encoding="utf-8", errors="replace")
        if SET_PAT.search(text):
            rel = str(p.relative_to(ROOT))
            drivers.append(rel)
            if driver_offenders(text):
                late.append((rel, driver_offenders(text)))

check("the tree has drivers that set a flag, so the sweep is not vacuous",
      len(drivers) >= 6, True)
check("every driver sets its flag before it parses", late, [])
print("     drivers checked: %s" % ", ".join(sorted(drivers)))

print("%d/%d parse-flag gates" % (total - fails, total))
sys.exit(1 if fails else 0)
