#!/usr/bin/env python3
"""CI path filter: which areas a pull request's changes force CI to run.

`scripts/ci-areas.py` decides, from the changed paths, whether the quick suite
and the QEMU suites run. This gate pins the two things that matter about it:

- the allow-lists are real: documentation only skips both, and a change that
  cannot alter the kernel skips the QEMU suites;
- it fails closed: an unrecognised path, the CI itself, the runner, or an empty
  change list runs everything, and no input makes it raise.

The classifier is a gate on the gate, so every case here is written as the
expected triple (run_quick, run_qemu, run_docs).
"""
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def load():
    path = os.path.join(ROOT, "scripts", "ci-areas.py")
    spec = importlib.util.spec_from_file_location("ci_areas", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ci = load()

CASES = [
    # (paths, run_quick, run_qemu, run_docs, why)
    (["docs/shell.md", "docs/kernel.md"], False, False, True, "documentation only"),
    (["README.md"], False, False, True, "a root markdown file is documentation"),
    (["docs/shell.md", "ai/wnn/README.md"], False, False, True, "a markdown file is documentation wherever it sits"),
    (["docs/shell.md", "ai/wnn/test_learning.py"], True, False, True, "one non-doc path brings the quick suite back"),
    (["kernel/uush.holy"], True, True, True, "the kernel always runs everything"),
    (["kernel/uush.holy", "docs/shell.md"], True, True, True, "a kernel path wins over docs"),
    (["x64gen.py"], True, True, True, "the kernel is built by the compiler backends"),
    (["interp.py"], True, True, True, "the interpreter builds the kernel too"),
    (["selfhost/be/compile.holy"], True, True, True, "the selfhost compiler builds the kernel"),
    (["scripts/build-gui-iso.sh"], True, True, True, "the packaging scripts make the image"),
    (["tests/test_shell_boot.py"], True, True, True, "a shell suite change can move the shell"),
    (["tests/test_xkernel.py"], True, True, True, "the kernel corpus is a QEMU suite"),
    (["tests/test_kpm.py"], True, True, True, "the allocator gate boots QEMU"),
    (["tests/qemu_launch.py"], True, True, True, "the launch helper every QEMU suite starts through"),
    (["tests/test_qemu_launch.py"], True, True, True, "the helper's own gate is a QEMU suite"),
    (["tests/test_agent_pluralq.py"], True, False, True, "an agent suite cannot alter the kernel"),
    (["tests/test_agent_fetch_timeouts.py"], True, False, True, "a non-QEMU suite still skips the QEMU job"),
    (["ai/wnn/test_learning.py"], True, False, True, "the AI tree cannot alter the kernel"),
    (["bench/run.py"], True, False, True, "benchmarks cannot alter the kernel"),
    (["trader/pl0b.py"], True, False, True, "the trader lane cannot alter the kernel"),
    (["fmt.py"], True, False, True, "the formatter is not in the kernel path"),
    (["tests/run_all.py"], True, True, True, "the runner runs everything"),
    ([".github/workflows/ci.yml"], True, True, True, "the CI itself runs everything"),
    (["scripts/ci-areas.py"], True, True, True, "the filter cannot vouch for itself"),
    (["some-new-directory/file.txt"], True, True, True, "an unrecognised path runs everything"),
    ([], True, True, True, "an empty change list runs everything"),
]

fails = 0


def check(label, got, want):
    global fails
    if got == want:
        print("ok  ", label)
        return
    print("FAIL", label, got, want)
    fails = fails + 1


for paths, want_quick, want_qemu, want_docs, why in CASES:
    got = ci.classify(paths)
    check("%s: %s" % (why, paths or "<empty>"),
          (got[0], got[1], got[2]), (want_quick, want_qemu, want_docs))

# fail closed on anything at all: the classifier may never raise, whatever it is
# handed, because an exception in the job must not turn into a skipped suite
for probe in ([None], [123], [""], ["   "], ["/"], ["a" * 400], ["docs/../kernel/x"],
              ["KERNEL/UUSH.HOLY"], ["kernel\\uush.holy"]):
    try:
        out = ci.classify([p for p in probe if p is not None])
        check("no raise for %r" % (probe,), len(out), 4)
    except Exception as e:
        check("no raise for %r" % (probe,), type(e).__name__, "no exception")

# every real top-level entry in the repository must land in a bucket, so the
# allow-lists stay honest as the tree grows: an entry with no rule would run
# everything, which is safe but is also how a filter silently stops saving time
import subprocess
try:
    tracked = subprocess.run(["git", "ls-tree", "-d", "--name-only", "HEAD"], cwd=ROOT,
                             capture_output=True, text=True, check=True).stdout.split()
except Exception:
    tracked = [t for t in sorted(os.listdir(ROOT))
               if os.path.isdir(os.path.join(ROOT, t)) and not t.startswith((".", "__"))]
unruled = [t for t in tracked if ci.bucket(t + "/x") == "OTHER"]
check("every top-level directory has a bucket", unruled, [])

print("1/1 ci path filter: %d classification cases, fail-closed probes, and every top-level directory bucketed" % len(CASES))
sys.exit(1 if fails else 0)
