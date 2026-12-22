#!/usr/bin/env python3
"""Where the repl keeps its state (B69).

The repl used to open fourteen state files by bare name in whatever directory
it was started from. Run it in a checkout and it left all fourteen in the repo
root, one `git add -A` away from being committed - which is exactly what
happened to agent-memory.json in the first B68 patch.

The state now goes to a state directory: HS_AGENT_STATE_DIR, else
$XDG_STATE_HOME/holyshit/agent, else $HOME/.local/state/holyshit/agent. There is
no fallback to the current directory, and the case below proves the no-base
path dies loudly instead of quietly writing next to the source.

The last case is the one that keeps the sweep honest: every test that starts the
repl has to say where the state goes, so no test can inherit a real HOME and
pass because it wrote into the runner's own state directory.
"""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPL = ROOT / "agent" / "repl.holy"
BUILD_TIMEOUT = 90
RUN_TIMEOUT = 60
STATE_NAMES = [
    "agent-memory.json", "wiki-memory.json", "agent-patterns.json",
    "agent-attestations.json", "agent-delegation.json",
    "agent-learned-log.json", "agent-manifest.json", "agent-registry.json",
    "agent-tripwire.json", "agent-reviewers.json",
    "agent-selfeval-report.json", "agent-selfeval-ledger.json",
    "agent-selfeval-baseline-frozen.json",
    "agent-selfeval-baseline-rolling.json",
]
MISSING = "cannot place its state directory"

fails = 0
total = 0


def check(label, got, want):
    global fails, total
    total += 1
    if got == want:
        print("ok   %s" % label)
    else:
        fails += 1
        print("FAIL %s: got %r want %r" % (label, got, want))


def env_with(**kw):
    """The test's own environment, with the state-dir variables under control."""
    e = dict(os.environ)
    for name in ("HS_AGENT_STATE_DIR", "XDG_STATE_HOME", "HOME"):
        e.pop(name, None)
    e["HSPATH"] = str(ROOT)
    e.update(kw)
    return e


def checkout(tmp):
    """A clean git checkout, so 'the tree stayed clean' means something."""
    d = tmp / "checkout"
    d.mkdir()
    (d / "keep.txt").write_text("keep\n")
    for argv in (["init", "-q", "."], ["add", "-A"],
                 ["-c", "user.email=a@b", "-c", "user.name=a", "commit", "-qm", "init"]):
        r = subprocess.run(["git", "-C", str(d)] + argv, capture_output=True,
                           text=True, timeout=60)
        assert r.returncode == 0, r.stderr[-300:]
    return d


def status(d):
    r = subprocess.run(["git", "-C", str(d), "status", "--porcelain"],
                       capture_output=True, text=True, timeout=60)
    return r.stdout


def run_repl(tmp, argv, env, cwd):
    return subprocess.run(argv, input="quit\n", capture_output=True, text=True,
                          env=env, cwd=str(cwd), timeout=RUN_TIMEOUT)


# 1. the names in .gitignore and the names the repl uses are the same set,
#    in both directions, so neither list can drift without this failing.
used = set(re.findall(r'sdir \+ "/([^"]+)"', REPL.read_text(encoding="utf-8")))
ignored = {n for n in STATE_NAMES
           if (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines().count(n)}
check("the repl uses the fourteen state names this test knows",
      sorted(used), sorted(STATE_NAMES))
check("the .gitignore lists the same fourteen names", sorted(ignored),
      sorted(STATE_NAMES))

# 2. each of them really is ignored, checked by git rather than by reading
not_ignored = []
for name in STATE_NAMES:
    r = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", "--no-index",
                        name], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        not_ignored.append(name)
check("git ignores every old state name", not_ignored, [])

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    co = checkout(tmp)
    clean_before = status(co)

    # 3. the native build, run in a clean checkout, writes to the state dir
    exe = tmp / "repl"
    b = subprocess.run([sys.executable, str(ROOT / "hs.py"), "build", str(REPL),
                        "-o", str(exe)], capture_output=True, text=True,
                       env=env_with(), timeout=BUILD_TIMEOUT)
    check("the repl builds natively", b.returncode, 0)
    state = tmp / "state-native"
    r = run_repl(tmp, [str(exe)], env_with(HS_AGENT_STATE_DIR=str(state)), co)
    check("a native run in a checkout exits 0", r.returncode, 0)
    check("a native run writes its memory into the state directory",
          sorted(p.name for p in state.glob("*.json")), ["agent-memory.json"])
    check("a native run leaves the checkout clean", status(co), clean_before)

    # 4. the interpreter route does the same
    state_i = tmp / "state-interp"
    r = run_repl(tmp, [sys.executable, str(ROOT / "interp.py"), str(REPL)],
                 env_with(HS_AGENT_STATE_DIR=str(state_i)), co)
    check("an interpreter run exits 0", r.returncode, 0)
    check("an interpreter run writes into the state directory",
          sorted(p.name for p in state_i.glob("*.json")), ["agent-memory.json"])
    check("an interpreter run leaves the checkout clean", status(co), clean_before)

    # 5. HOME alone: the XDG state directory under the home directory
    home = tmp / "home"
    home.mkdir()
    r = run_repl(tmp, [sys.executable, str(ROOT / "interp.py"), str(REPL)],
                 env_with(HOME=str(home)), co)
    check("with only HOME set the run exits 0", r.returncode, 0)
    check("with only HOME set the state lands in ~/.local/state",
          (home / ".local" / "state" / "holyshit" / "agent" / "agent-memory.json").is_file(),
          True)

    # 6. XDG_STATE_HOME alone, and it outranks HOME
    xdg = tmp / "xdg"
    r = run_repl(tmp, [sys.executable, str(ROOT / "interp.py"), str(REPL)],
                 env_with(HOME=str(home), XDG_STATE_HOME=str(xdg)), co)
    check("with XDG_STATE_HOME set the run exits 0", r.returncode, 0)
    check("XDG_STATE_HOME outranks HOME",
          (xdg / "holyshit" / "agent" / "agent-memory.json").is_file(), True)

    # 7. the explicit override outranks both
    both = tmp / "both"
    r = run_repl(tmp, [sys.executable, str(ROOT / "interp.py"), str(REPL)],
                 env_with(HOME=str(home), XDG_STATE_HOME=str(xdg),
                          HS_AGENT_STATE_DIR=str(both)), co)
    check("HS_AGENT_STATE_DIR outranks XDG_STATE_HOME and HOME",
          (both / "agent-memory.json").is_file(), True)

    # 8. no base at all: a loud death, and nothing written next to the source.
    #    This is the path that keeps the hazard from coming back, so it is run
    #    on both routes rather than asserted.
    for tag, argv in (("interpreter", [sys.executable, str(ROOT / "interp.py"), str(REPL)]),
                      ("native", [str(exe)])):
        before = sorted(p.name for p in co.iterdir())
        r = run_repl(tmp, argv, env_with(), co)
        out = r.stdout + r.stderr
        check("with no base at all the %s run fails" % tag, r.returncode != 0, True)
        check("the %s failure names the three variables" % tag, MISSING in out, True)
        check("the %s failure writes nothing into the checkout" % tag,
              sorted(p.name for p in co.iterdir()), before)
        check("the checkout is still clean after the %s failure" % tag,
              status(co), clean_before)

# 9. the sweep: every test that starts the repl says where the state goes,
#    either itself or through the one shared runner it inherits. The shared
#    runner is checked too, so the exemption cannot become a hole.
DATA_LINE = re.compile(r"""^["'][^"']*repl\.holy["']\s*:""")


def starts_the_repl(text):
    """True when the file actually starts the repl.

    A line that merely names the path is not a spawn: test_real_corpus.py lists
    "agent/repl.holy" in its exclusion map with the reason B66 owns it, and the
    first version of this sweep counted that as a spawner and demanded a state
    variable from a suite that never runs the repl. Comments and dict keys are
    skipped, everything else still counts, so the sweep keeps its teeth."""
    for line in text.splitlines():
        if "repl.holy" not in line or "agent" not in line:
            continue
        stripped = line.strip()
        if stripped.startswith("#") or DATA_LINE.match(stripped):
            continue
        return True
    return False


# the detector itself, both ways: a data line is not a spawn, a spawn is
check("a data line naming the repl is not a spawn",
      starts_the_repl('    "agent/repl.holy": "B66 owns it",\n'), False)
check("a comment naming the repl is not a spawn",
      starts_the_repl("# agent/repl.holy is owned by B66\n"), False)
check("a spawn line is a spawn",
      starts_the_repl('    [sys.executable, "interp.py", "agent/repl.holy"],\n'), True)


spawners = sorted(p.name for p in (ROOT / "tests").glob("*.py")
                  if starts_the_repl(p.read_text(encoding="utf-8", errors="replace")))
missing = []
for name in spawners:
    text = (ROOT / "tests" / name).read_text(encoding="utf-8", errors="replace")
    if "HS_AGENT_STATE_DIR" in text:
        continue
    if "from test_agent_shadow import" in text and "run" in text:
        continue
    missing.append(name)
check("every test that starts the repl sets HS_AGENT_STATE_DIR", missing, [])
shared = (ROOT / "tests" / "test_agent_shadow.py").read_text(encoding="utf-8")
check("the shared runner sets HS_AGENT_STATE_DIR for every run",
      'HS_AGENT_STATE_DIR=str(cwd)' in shared, True)
check("the sweep looked at the whole set of repl tests", len(spawners) >= 20, True)

print("%d/%d agent state-directory gates" % (total - fails, total))
sys.exit(1 if fails else 0)
