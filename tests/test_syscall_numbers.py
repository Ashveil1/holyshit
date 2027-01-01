#!/usr/bin/env python3
"""Syscall numbers: one number, one syscall.

Parses kernel/ksyscall.holy and fails when two SYS_* constants share a number.
That is not a style rule: dispatch() tests in order, so the first match wins and
the second syscall silently answers with the first one's result. It happened -
SYS_WALL was added as 110 while master's #670 had given 110 to SYS_MEM, and the
wall clock is tested first, so every `mem` call returned the time of day and no
clock test could see it.

Also checks that every SYS_* constant is actually reached by dispatch(), so a
number is not defined and then forgotten.

And that no guest passes a numeric literal to dispatch(). SYS_WALL moving from
110 to 111 caught one: kernel/walltest.holy called dispatch(110) and after the
renumber it was reading SYS_MEM, which never changes, so the wall gate reported
a frozen clock instead of a stale constant - a failure three steps from its
cause."""
from pathlib import Path
import re
ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / 'kernel/ksyscall.holy'
# Constants that are deliberately not dispatched by name in this file.
NOT_DISPATCHED = set()


def constants(text):
    out = []
    for line in text.splitlines():
        m = re.match(r'^(SYS_[A-Z0-9_]+)\s*=\s*(\d+)\s*$', line)
        if m:
            out.append((m.group(1), int(m.group(2))))
    return out


def literal_dispatches():
    """A dispatch() call whose number is written out instead of named."""
    bad = []
    for path in sorted((ROOT / 'kernel').glob('*.holy')):
        for line_no, line in enumerate(path.read_text().splitlines(), 1):
            m = re.search(r'dispatch\(\s*(\d+)\b', line)
            if m:
                bad.append(f'{path.name}:{line_no} dispatch({m.group(1)})')
    return bad


def main():
    text = SOURCE.read_text()
    consts = constants(text)
    assert consts, 'no SYS_* constants found in kernel/ksyscall.holy'
    by_number = {}
    for name, number in consts:
        by_number.setdefault(number, []).append(name)
    clashes = {n: names for n, names in by_number.items() if len(names) > 1}
    assert not clashes, 'syscall numbers claimed twice: ' + '; '.join(
        f'{n} = {", ".join(names)}' for n, names in sorted(clashes.items()))
    missing = [name for name, _ in consts
               if name not in NOT_DISPATCHED and f'nr == {name}' not in text]
    assert not missing, 'defined but never dispatched: ' + ', '.join(sorted(missing))
    literals = literal_dispatches()
    assert not literals, ('a dispatch() call hardcodes its number instead of '
                          'naming the constant, so a renumber silently leaves it '
                          'calling another syscall: ' + '; '.join(literals))
    print(f'ok {len(consts)} syscalls, {len(by_number)} distinct numbers, '
          f'every one dispatched, every call names its constant')


if __name__ == '__main__':
    main()
