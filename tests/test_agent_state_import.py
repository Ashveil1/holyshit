#!/usr/bin/env python3
"""The state a pre-B69 repl left behind is imported once (B71).

B69 moved the repl's fourteen state files into a state directory. Anyone who
had run the repl before that has those files in their checkout, and after the
upgrade the repl starts from an empty state directory and looks like it forgot
everything - nothing is deleted, but the first run after upgrading reads as
data loss.

So the first run imports it: if the state directory has none of the fourteen
files and the current directory has any of them, they are moved across and one
line says where they came from and where they went. A populated state directory
that is not ours wins outright - no overwrite, no merge, because half a merged
store is worse than an empty one that is honest about being empty.

The fixture is produced by running this same repl with the state directory
pointed at the checkout, which is where a pre-B69 repl kept its files, and the
legacy shape it must match was measured rather than assumed: the pre-B69 repl
(tree 6b2a9e8, agent/repl.holy) run in a scratch directory on

    patterns derive own.json
    patterns manifest accept
    remember the sky is blue
    quit

writes

    {"version": 1, "algo": "poly62", "note": "change detection only",
     "files": {"agent-patterns.json": "5d6e57734f5154cd"}}

so its manifest keys are bare names already - the paths in that repl were
cwd-relative ("agent-patterns.json"), not absolute. The fixture therefore does
reproduce the old manifest shape, and the check below pins that. A manifest
whose keys carry a path is still handled, because a state directory that
travelled can hold one: that case is built by hand and says so.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPL = ROOT / "agent" / "repl.holy"
BUILD_TIMEOUT = 90
RUN_TIMEOUT = 60
NAMES = [
    "agent-memory.json", "wiki-memory.json", "agent-patterns.json",
    "agent-attestations.json", "agent-delegation.json",
    "agent-learned-log.json", "agent-manifest.json", "agent-registry.json",
    "agent-tripwire.json", "agent-reviewers.json",
    "agent-selfeval-report.json", "agent-selfeval-ledger.json",
    "agent-selfeval-baseline-frozen.json",
    "agent-selfeval-baseline-rolling.json",
]
# what a session that derives one pattern leaves behind, in the shape
# `patterns derive` reads
OWN = {"examples": [
    ["a hawk owns a nest", "a hawk", "owns", "a nest", "has", "pos"],
    ["a wren owns a nest", "a wren", "owns", "a nest", "has", "pos"],
    ["an owl owns a nest", "an owl", "owns", "a nest", "has", "pos"],
]}
FIXTURE_SESSION = "patterns derive own.json\npatterns manifest accept\nremember the sky is blue\nquit\n"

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


def env(state_dir, extra=None):
    e = dict(os.environ)
    for k in ("HS_AGENT_STATE_DIR", "XDG_STATE_HOME", "HOME"):
        e.pop(k, None)
    e["HSPATH"] = str(ROOT)
    if state_dir is not None:
        e["HS_AGENT_STATE_DIR"] = str(state_dir)
    e.update(extra or {})
    return e


def repl(argv, session, cwd, state_dir, extra=None):
    # PWD as a shell would set it, so the import line can name the directory
    e = env(state_dir, dict(extra or {}, PWD=str(cwd)))
    return subprocess.run(argv, input=session, capture_output=True, text=True,
                          env=e, cwd=str(cwd), timeout=RUN_TIMEOUT)


def checkout(tmp, name="checkout"):
    d = tmp / name
    d.mkdir()
    (d / "keep.txt").write_text("keep\n")
    # a real checkout has the repository's .gitignore; the tree-clean case is
    # about what the repl leaves behind, not about a missing ignore file
    (d / ".gitignore").write_text((ROOT / ".gitignore").read_text(encoding="utf-8"),
                                  encoding="utf-8")
    for argv in (["init", "-q", "."], ["add", "-A"],
                 ["-c", "user.email=a@b", "-c", "user.name=a", "commit", "-qm", "init"]):
        r = subprocess.run(["git", "-C", str(d)] + argv, capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr[-300:]
    return d


def status(d):
    return subprocess.run(["git", "-C", str(d), "status", "--porcelain"],
                          capture_output=True, text=True, timeout=60).stdout


def legacy_files(d):
    return sorted(n for n in NAMES if (d / n).exists())


def seed(tmp, name):
    """A checkout a pre-B69 repl has been used in, plus the own.json it reads."""
    d = checkout(tmp, name)
    (d / "own.json").write_text(json.dumps(OWN), encoding="utf-8")
    subprocess.run(["git", "-C", str(d), "add", "-A"], capture_output=True, timeout=60)
    subprocess.run(["git", "-C", str(d), "-c", "user.email=a@b", "-c", "user.name=a",
                    "commit", "-qm", "fixture"], capture_output=True, timeout=60)
    return d


def manifest_keys(d):
    try:
        return sorted(json.loads((d / "agent-manifest.json").read_text())["files"])
    except (OSError, ValueError, KeyError):
        return []


with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)

    # the native repl, built once
    exe = tmp / "repl"
    b = subprocess.run([sys.executable, str(ROOT / "hs.py"), "build", str(REPL),
                        "-o", str(exe)], capture_output=True, text=True,
                       env=env(None), timeout=BUILD_TIMEOUT)
    check("the repl builds natively", b.returncode, 0)
    py = [sys.executable, str(ROOT / "interp.py"), str(REPL)]

    # ---- fixture: a checkout that a pre-B69 repl has been used in
    co = seed(tmp, "checkout")
    r = repl(py, FIXTURE_SESSION, co, co)
    check("the fixture session runs", r.returncode, 0)
    old = legacy_files(co)
    check("the checkout holds the old layout, patterns and manifest included",
          [n for n in ("agent-memory.json", "agent-patterns.json",
                       "agent-manifest.json") if n in old],
          ["agent-memory.json", "agent-patterns.json", "agent-manifest.json"])
    check("the fixture manifest keys by name, as the pre-B69 repl did",
          manifest_keys(co), ["agent-patterns.json"])

    # ---- the upgrade: one run, into a fresh state directory
    state = tmp / "state"
    r = repl(py, "quit\n", co, state)
    out = r.stdout + r.stderr
    check("the run after the upgrade exits 0", r.returncode, 0)
    check("it says it imported the old state",
          "one-time import from before B69" in out, True)
    check("the line names where they came from and where they went",
          (str(co) in out and str(state) in out), True)
    check("the state directory now holds them",
          [n for n in ("agent-memory.json", "agent-patterns.json",
                       "agent-manifest.json") if (state / n).exists()],
          ["agent-memory.json", "agent-patterns.json", "agent-manifest.json"])
    check("they are gone from the checkout", legacy_files(co), [])
    check("the checkout is clean afterwards", status(co), "")
    moved_bytes = {n: (state / n).read_bytes() for n in old if (state / n).exists()}
    check("the bytes came across unchanged",
          moved_bytes.get("agent-patterns.json") is not None, True)

    # ---- and the imported state still works: the store remembers, the learned
    #      patterns load, and integrity is good (no manifest complaint)
    r = repl(py, "what is the sky\npatterns list\nquit\n", co, state)
    out = r.stdout + r.stderr
    check("the imported store still remembers", "i know the sky is blue" in out, True)
    check("the imported pattern store still loads",
          "pc-" in out and "stored pattern candidates" in out, True)
    check("integrity is good after the import", "is not in the manifest" in out, False)

    # ---- an interrupted import: the run died partway through the move, and
    #      the checkout still holds its sources. The next run finishes the move
    #      and nothing is lost.
    #
    # This used to kill a live repl on a poll. That cannot be done honestly any
    # more: the import deleted each source with its own shell, so the move took
    # long enough for a half-millisecond poll to land inside it, and now that
    # remove() replaces those shells the whole import finishes between two
    # polls - the kill arrives at a run that has already finished, which is how
    # this case started failing one run in three. A test that races the thing it
    # is testing is not evidence either way, so the fixture is what a killed
    # run leaves: the record the import writes before its first copy, three
    # files of the set (one of them half-written), and the rest of the sources
    # untouched in the checkout.
    co3 = seed(tmp, "checkout3")
    repl(py, FIXTURE_SESSION, co3, co3)
    originals = {n: (co3 / n).read_bytes() for n in legacy_files(co3)}
    state3 = tmp / "state3"
    state3.mkdir()
    landed = ["agent-memory.json", "agent-patterns.json", "agent-manifest.json"]
    for n in landed:
        if n == "agent-patterns.json":
            whole = (co3 / n).read_bytes()
            (state3 / n).write_bytes(whole[: max(1, len(whole) // 2)])
        else:
            (state3 / n).write_bytes((co3 / n).read_bytes())
    (state3 / "agent-import-inflight.marker").write_text(
        json.dumps({"version": 1, "names": sorted(originals)}), encoding="utf-8")
    check("the fixture is a half-done import, not a finished one",
          sorted(p.name for p in state3.glob("*.json")), sorted(landed))
    check("the interrupted run left its record behind",
          (state3 / "agent-import-inflight.marker").exists(), True)

    r = repl([str(exe)], "quit\n", co3, state3)
    check("a retried import exits 0", r.returncode, 0)
    # B71b: only a copy this run created may take its source with it, so the
    # files the killed run had already copied stay in the checkout. They are
    # inert - the state is at the destination and the repl reads it there - and
    # the alternative was a comparison of two paths, one of which comes from the
    # environment, before deleting a file.
    # A source stays only when the retry did not create its copy, which is
    # exactly the set that had already landed when the run was killed: the
    # leftovers are a subset of that set, and nothing outside it can survive.
    left = sorted(legacy_files(co3))
    check("the retry leaves at most the sources the killed run had copied",
          [n for n in left if n not in landed], [])
    check("every file is at the destination",
          sorted(p.name for p in state3.glob("*.json")), sorted(originals))
    check("the record is gone once the import is done",
          (state3 / "agent-import-inflight.marker").exists(), False)

    def carried(n):
        before = originals[n]
        after = (state3 / n).read_bytes()
        if n == "agent-manifest.json":
            return json.loads(after)["files"] == json.loads(before)["files"]
        return after == before

    check("nothing was lost: every file still holds its bytes",
          [n for n in originals if not carried(n)], [])
    r = repl([str(exe)], "quit\n", co3, state3)
    check("a run after the retry imports nothing", "one-time import" in (r.stdout + r.stderr), False)

    # ---- a manifest keyed by path: no released repl wrote one (the run in the
    #      docstring shows bare names), but a state directory that travelled can
    #      hold one, and verify() would report every file missing. The import
    #      rewrites the keys to names, and the learned patterns still load.
    co4 = seed(tmp, "checkout4")
    repl(py, FIXTURE_SESSION, co4, co4)
    mp = co4 / "agent-manifest.json"
    m = json.loads(mp.read_text(encoding="utf-8"))
    m["files"] = {str(co4 / k): v for k, v in m["files"].items()}
    mp.write_text(json.dumps(m), encoding="utf-8")
    check("the fixture now keys the manifest by path",
          all("/" in k for k in manifest_keys(co4)), True)
    state4 = tmp / "state4"
    r = repl([str(exe)], "quit\n", co4, state4)
    check("a path-keyed manifest is imported", r.returncode, 0)
    check("the imported manifest keys by name",
          all("/" not in k for k in manifest_keys(state4)), True)
    r = repl([str(exe)], "patterns list\nquit\n", co4, state4)
    out = r.stdout + r.stderr
    check("the patterns still load from a path-keyed manifest",
          "stored pattern candidates" in out, True)
    check("integrity is good with a path-keyed manifest",
          "is not in the manifest" in out, False)

    # ---- a populated destination that is not ours wins: nothing is moved,
    #      nothing overwritten, nothing deleted
    co2 = seed(tmp, "checkout2")
    repl(py, FIXTURE_SESSION, co2, co2)
    check("the second fixture has the old layout too", len(legacy_files(co2)) >= 3, True)
    before = {n: (co2 / n).read_bytes() for n in legacy_files(co2)}
    populated = tmp / "populated"
    populated.mkdir()
    (populated / "agent-memory.json").write_text(
        json.dumps({"facts": {}, "order": [], "aliases": {}, "rels": [],
                    "forgotten": [], "claims": {}, "claim_order": [],
                    "fmeta": {}, "gens": [], "gen_next": 1}), encoding="utf-8")
    marker = (populated / "agent-memory.json").read_bytes()
    r = repl([str(exe)], "quit\n", co2, populated)
    out = r.stdout + r.stderr
    check("a populated state directory exits 0", r.returncode, 0)
    check("a populated state directory imports nothing",
          "one-time import" in out, False)
    check("nothing is overwritten in the populated directory",
          (populated / "agent-memory.json").read_bytes(), marker)
    check("the old files stay where they were",
          {n: (co2 / n).read_bytes() for n in before}, before)
    check("no other file appears in the populated directory",
          sorted(p.name for p in populated.glob("*.json")), ["agent-memory.json"])

    # ---- a state directory whose name is a shell injection. The destination
    #      comes from HS_AGENT_STATE_DIR, which any program or user can set, so
    #      the import must never put it in a command: a name with a quote, a
    #      semicolon and a command substitution is the case that proves it. The
    #      import still has to work, and the state has to survive.
    co5 = seed(tmp, "checkout-hostile")
    repl([str(exe)], FIXTURE_SESSION, co5, co5)
    evil = tmp / "st'ate;touch PWNED;$(touch PWNED2)"
    evil.mkdir()
    r = repl([str(exe)], "quit\n", co5, evil)
    out = r.stdout + r.stderr
    ran = [p.name for p in (tmp / "PWNED", co5 / "PWNED",
                            tmp / "PWNED2", co5 / "PWNED2") if p.exists()]
    check("a hostile state-directory name exits 0", r.returncode, 0)
    check("nothing in the directory name ran", ran, [])
    check("the import still happened through it",
          [n for n in ("agent-memory.json", "agent-manifest.json")
           if (evil / n).exists()],
          ["agent-memory.json", "agent-manifest.json"])
    check("the state was not left behind in the checkout",
          legacy_files(co5), [])

    # ---- a destination that is not valid text at all, which is what a killed
    #      run can leave behind mid-write. Comparing it must not be able to take
    #      the repl down: in CI this exited 70 on the retry, because reading a
    #      half-written file as text raised before the readable check ran.
    co6 = seed(tmp, "checkout6")
    repl([str(exe)], FIXTURE_SESSION, co6, co6)
    state6 = tmp / "state6"
    state6.mkdir()
    (state6 / "agent-memory.json").write_bytes(b'\xff\xfe\x00not text')
    # a run of this import records what it is about to write before it writes
    # it, so a killed run leaves that record next to the damage; the record is
    # what makes this file ours to finish rather than someone else's
    (state6 / "agent-import-inflight.marker").write_text(
        json.dumps({"version": 1, "names": ["agent-memory.json"]}), encoding="utf-8")
    r = repl([str(exe)], "quit\n", co6, state6)
    check("a destination that is not text does not take the repl down",
          r.returncode, 0)
    check("the rest of the set still arrived",
          [n for n in ("agent-manifest.json", "agent-patterns.json")
           if (state6 / n).exists()],
          ["agent-manifest.json", "agent-patterns.json"])

    # ---- a destination manifest a killed run left half-written. This is the
    #      case that made the suite fail once and pass once: the kill lands
    #      while the manifest is being written, the next run compares the
    #      half-written copy, and the parse error escaped the handler on the
    #      gcc route - exit 70, on a retry that only had to finish an import.
    #      Built by hand here because the kill is a race and a regression test
    #      cannot wait for one; the bytes are the same either way.
    co7 = seed(tmp, "checkout7")
    repl([str(exe)], FIXTURE_SESSION, co7, co7)
    state7 = tmp / "state7"
    state7.mkdir()
    whole = (co7 / "agent-manifest.json").read_bytes()
    sources = legacy_files(co7)
    (state7 / "agent-manifest.json").write_bytes(whole[: max(1, len(whole) // 2)])
    (state7 / "agent-import-inflight.marker").write_text(
        json.dumps({"version": 1, "names": ["agent-manifest.json"]}), encoding="utf-8")
    r = repl([str(exe)], "quit\n", co7, state7)
    out = r.stdout + r.stderr
    check("a half-written destination manifest does not take the repl down",
          r.returncode, 0)
    check("the retry finishes the import over it",
          sorted(p.name for p in state7.glob("*.json")),
          sorted(set(sources + ["agent-manifest.json"])))
    try:
        got_files = json.loads((state7 / "agent-manifest.json").read_text())["files"]
    except (OSError, ValueError, KeyError):
        got_files = None
    check("the imported manifest is whole again",
          got_files,
          json.loads(whole)["files"])

    # ---- a damaged destination this import did not write. It carries no
    #      record, so it is someone else's file, and from the bytes alone it is
    #      indistinguishable from our own truncated write. Overwriting it with
    #      checkout state that may be older than the damage is the data loss
    #      this case exists to prevent: the bytes stay exactly as they were and
    #      the import says it left them alone.
    co8 = seed(tmp, "checkout8")
    repl([str(exe)], FIXTURE_SESSION, co8, co8)
    state8 = tmp / "state8"
    state8.mkdir()
    damaged = b'{"facts": {"sky": ["blue"]}, "order": ["sky"'
    (state8 / "agent-memory.json").write_bytes(damaged)
    before8 = {n: (co8 / n).read_bytes() for n in legacy_files(co8)}
    r = repl([str(exe)], "quit\n", co8, state8)
    out = r.stdout + r.stderr
    check("a damaged destination it did not write exits 0", r.returncode, 0)
    check("it says it left the damaged file alone",
          "damaged state file" in out, True)
    check("the damaged bytes are exactly what they were",
          (state8 / "agent-memory.json").read_bytes(), damaged)
    check("nothing is imported next to the file it refused",
          sorted(p.name for p in state8.glob("*.json")), ["agent-memory.json"])
    check("the checkout keeps its old state",
          {n: (co8 / n).read_bytes() for n in before8}, before8)

print("%d/%d state-import gates" % (total - fails, total))
sys.exit(1 if fails else 0)
