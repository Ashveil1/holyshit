#!/usr/bin/env python3
"""Gates about gates: the two shapes that made a gate stop testing.

Both shapes were found by hand on 2026-12-16, each after it had been green for
a while, and neither is visible in a normal suite failure:

  a probe that cannot fire   tests/test_ticks_x64.py ran a control program
                             written `def main(): print(42)`. The language never
                             calls main, so the control printed nothing on every
                             route - the interpreter included - and the failure
                             blamed the host instead of the probe.
  an artifact with no gate   selfhost/be/be.holy was compared byte for byte by
                             a suite that never compiled it, so an uncompilable
                             module passed. tests/test_mkbe_pipeline.py now
                             builds it.

This suite is the structural half of that lesson. It scans for embedded .holy
programs that define main() and never call it, and it keeps a manifest of every
committed generated artifact with the command that rebuilds it and the suite
that guards it, failing when an artifact has no guarding suite or when that
suite no longer invokes the builder.

Its limit, and it is the important sentence here: these are text-level checks.
They prove the suite mentions the builder, not that the built thing is what
gets asserted. A suite can pass this and still compare the wrong bytes. It
exists to catch the two mechanical mistakes cheaply, not to replace reading a
gate before trusting it.
"""
import ast
import glob
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------------------
# 1. An embedded .holy program that defines main() and never calls it.
#
# A program written that way still parses, still builds, and prints nothing, so
# every assertion about its output fails for a reason that has nothing to do
# with what the suite is testing. Suites that legitimately do this go in ALLOW
# with one line saying why, so the entry can be audited instead of inherited.
ALLOW = {
    # (no entries yet: nothing in the tree needs one. A suite that embeds a
    # program which must FAIL TO COMPILE is the usual legitimate case - it has
    # no call site because it is never meant to run. Add it here with that
    # reason, naming the suite, not the program.)
}

MARKER_LINE = "def main("
CALL_LINE = "main()"


def embedded_programs(path):
    """-> every string constant in `path` that looks like a .holy program."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            tree = ast.parse(f.read())
    except SyntaxError:
        return
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", None)
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                docstrings.add(id(body[0].value))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        if id(node) in docstrings:
            continue
        # a program defines main on its own line; prose that mentions
        # `def main(): print(42)` mid-sentence is not a program
        lines = node.value.splitlines()
        if not any(line.strip().startswith(MARKER_LINE) for line in lines):
            continue
        # a one-line constant is the marker itself, not a program: a program
        # has a definition line and at least one body line under it
        if "\n" not in node.value:
            continue
        yield node.value


def calls_main(program):
    # top level only: an indented main() inside another function is not the
    # program's entry point
    return any(line.strip() == CALL_LINE and line == line.lstrip()
               for line in program.splitlines())


def probe_checks():
    passed = failed = 0
    seen_allow = set()
    for path in sorted(glob.glob(os.path.join(HERE, "test_*.py"))):
        name = os.path.basename(path)
        if os.path.abspath(path) == os.path.abspath(__file__):
            continue  # this suite carries the marker text itself
        for program in embedded_programs(path):
            if calls_main(program):
                passed += 1
                continue
            if name in ALLOW and ALLOW[name].strip():
                seen_allow.add(name)
                passed += 1
                continue
            failed += 1
            first = " / ".join(program.strip().splitlines()[:2])[:90]
            print(f"FAIL {name}: an embedded program defines main() and never calls it, "
                  f"so it prints nothing on every route: {first}")
    for name, why in ALLOW.items():
        if not why.strip():
            failed += 1
            print(f"FAIL ALLOW[{name}]: an allow-list entry needs a reason on the same line")
        elif not os.path.isfile(os.path.join(HERE, name)):
            failed += 1
            print(f"FAIL ALLOW[{name}]: names a suite that does not exist")
    return passed, failed


# ---------------------------------------------------------------------------
# 2. A committed generated artifact with no gate that rebuilds it.
#
# Each entry: the artifact, the command that regenerates or rebuilds it, and the
# suite that must invoke that command. A new generated artifact that nobody adds
# here fails the marker scan below, and an entry whose suite stops invoking the
# builder fails the token check - the two ways this went wrong before.
ARTIFACTS = {
    "docs/errors.md": ("scripts/gen_errors.py", "test_generated_current.py"),
    "docs/api.json": ("scripts/gen_api.py", "test_generated_current.py"),
    "docs/builtins.md": ("scripts/gen_api.py", "test_generated_current.py"),
    "selfhost/lspdata.holy": ("scripts/gen_lspdata.py", "test_generated_current.py"),
    "selfhost/be/be.holy": ("scripts/mkbe.sh", "test_mkbe_pipeline.py"),
    "selfhost/be/irbuild.holy": ("scripts/mkirbuild.py", "test_generated_current.py"),
    "bootstrap/hs-hosted-x86_64": ("scripts/verify-hosted-seed.py", "test_hosted_seed.py"),
}

# Where a "generated, do not edit" marker is a promise this manifest must keep,
# and the phrases that count as such a marker.
MARKER_DIRS = ("docs", "selfhost", "bootstrap", "agent")
MARKERS = ("do not edit by hand", "DO NOT EDIT BY HAND", "GENERATED by",
           "Generated by", "(generated")


def marked_files():
    found = []
    for d in MARKER_DIRS:
        base = os.path.join(ROOT, d)
        for path in glob.glob(os.path.join(base, "**", "*"), recursive=True):
            if not os.path.isfile(path):
                continue
            if os.path.getsize(path) > 2_000_000:
                continue
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    head = "".join(f.readlines()[:5])
            except OSError:
                continue
            if any(m in head for m in MARKERS):
                found.append(os.path.relpath(path, ROOT))
    return found


def artifact_checks():
    passed = failed = 0
    marked = marked_files()
    for rel in marked:
        if rel in ARTIFACTS:
            passed += 1
            continue
        failed += 1
        print(f"FAIL {rel}: says it is generated, and no gate in ARTIFACTS rebuilds it")
    for rel, (builder, suite) in ARTIFACTS.items():
        if not os.path.isfile(os.path.join(ROOT, rel)):
            failed += 1
            print(f"FAIL {rel}: listed as an artifact but missing from the tree")
            continue
        suite_path = os.path.join(HERE, suite)
        if not os.path.isfile(suite_path):
            failed += 1
            print(f"FAIL {rel}: guarding suite {suite} does not exist")
            continue
        with open(suite_path, encoding="utf-8", errors="replace") as f:
            src = f.read()
        if builder not in src:
            failed += 1
            print(f"FAIL {rel}: {suite} guards it but never invokes {builder}")
            continue
        passed += 1
    return passed, failed


probe_passed, probe_failed = probe_checks()
art_passed, art_failed = artifact_checks()
total = probe_passed + probe_failed + art_passed + art_failed
ok = probe_passed + art_passed
print(f"{ok}/{total} gate self-checks: embedded programs call main(), every marked "
      f"artifact has a gate that rebuilds it")
sys.exit(1 if (probe_failed or art_failed) else 0)
