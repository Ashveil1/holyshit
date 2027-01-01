#!/usr/bin/env python3
"""Compositing oracles stay in the quick gate.

run_all.py pins slow suites into QUICK_SKIP: they still run in a full run, but a
quick gate skips them entirely. That is right for a suite that is merely slow and
wrong for the suites that are the oracle for the window path. test_winpresent and
test_winpaint were both pinned, so a win_move clamp that pushed any window
narrower than 48 pixels off screen passed every lane gate while the compositor
was wrong, and the full run only caught it after the fact.

This test fails when an oracle is pinned again. Unpinning one is meant to be a
deliberate edit to this file, made by someone who has decided the window path no
longer needs that check in the quick gate."""
from pathlib import Path
import ast

ROOT = Path(__file__).resolve().parent.parent
RUN_ALL = ROOT / 'tests/run_all.py'

# The suites that check the compositor's own behaviour. Add to this list when a
# suite becomes the thing that would catch a broken window path.
ORACLES = (
    'test_winpresent.py',
    'test_winpaint.py',
)


def quick_skip(path):
    tree = ast.parse(path.read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == 'QUICK_SKIP':
                    return tuple(ast.literal_eval(node.value))
    raise AssertionError('no QUICK_SKIP assignment found in tests/run_all.py')


def main():
    pinned = quick_skip(RUN_ALL)
    missing = [n for n in ORACLES if not (ROOT / 'tests' / n).is_file()]
    assert not missing, 'oracle suites named here do not exist: ' + ', '.join(missing)
    caught = [n for n in ORACLES if n in pinned]
    assert not caught, (
        'compositing oracles pinned out of the quick gate: ' + ', '.join(caught) +
        ' - they would run in no lane gate, which is how a broken win_move clamp '
        'shipped green. Remove them from QUICK_SKIP in tests/run_all.py.')
    print(f'ok {len(ORACLES)} compositing oracles all run in the quick gate: '
          + ', '.join(ORACLES))


if __name__ == '__main__':
    main()
