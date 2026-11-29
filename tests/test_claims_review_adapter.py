#!/usr/bin/env python3
"""claims-review-adapter suite: export determinism and selection, ingest
validation (coverage, unknown ids, duplicates, verdict tokens), and the
advisory-only invariant - no path from reviewer text to APPROVE_AS_FACT."""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ADAPTER = os.path.join(HERE, "..", "scripts", "claims-review-adapter.py")

STORE = {
    "facts": {"cat": ["is-a animal"]},
    "order": ["cat"],
    "claims": {
        "cl-1": {"id": "cl-1", "key": "cat", "value": "is-a mammal",
                 "polarity": "pos", "source_id": "corpus-1",
                 "kind": "corpus", "locator": "demo",
                 "revision": "", "span_text": "a cat is a mammal",
                 "excerpt": "a cat is a mammal", "status": "claim",
                 "review_id": "", "generation_id": 0, "superseded_by": ""},
        "cl-2": {"id": "cl-2", "key": "otol", "value": "is-in thailand",
                 "polarity": "pos", "source_id": "corpus-1",
                 "kind": "corpus", "locator": "demo",
                 "revision": "", "span_text": "otol is in thailand",
                 "excerpt": "otol is in thailand", "status": "claim",
                 "review_id": "", "generation_id": 0, "superseded_by": ""},
        "cl-3": {"id": "cl-3", "key": "dog", "value": "is-a mammal",
                 "polarity": "pos", "source_id": "text-1",
                 "kind": "text", "locator": "inline",
                 "revision": "", "span_text": "a dog is a mammal",
                 "excerpt": "a dog is a mammal", "status": "fact",
                 "review_id": "owner", "generation_id": 1,
                 "superseded_by": ""},
    },
    "claim_order": ["cl-1", "cl-2", "cl-3"],
}


def run(*argv, cwd=None):
    return subprocess.run([sys.executable, ADAPTER] + list(argv),
                          capture_output=True, text=True, cwd=cwd)


def export(tmp, store=None):
    sp = os.path.join(tmp, "agent-memory.json")
    with open(sp, "w", encoding="utf-8") as f:
        json.dump(store or STORE, f, ensure_ascii=False)
    os.makedirs(os.path.join(tmp, "reviews"), exist_ok=True)
    r = run("export", "--store", sp, "--out-dir", os.path.join(tmp, "reviews"))
    assert r.returncode == 0, r.stderr
    batch = [l for l in r.stdout.splitlines() if l.startswith("batch ")][0].split()[1].rstrip(':')
    return batch, os.path.join(tmp, "reviews")


with tempfile.TemporaryDirectory() as t0, tempfile.TemporaryDirectory() as t1:
    b0, d0 = export(t0)
    b1, d1 = export(t1)
    assert b0 == b1, "batch id must be content-derived, not path- or clock-derived"
    assert open(os.path.join(d0, f"review-request-{b0}.json"), "rb").read() == \
           open(os.path.join(d1, f"review-request-{b1}.json"), "rb").read(), \
           "same pending set must give byte-identical requests"
    req = json.load(open(os.path.join(d0, f"review-request-{b0}.json"), encoding="utf-8"))
    assert req["schema"] == "claims-review-request-v1" and req["advisory_only"] is True
    assert [c["id"] for c in req["claims"]] == ["cl-1", "cl-2"], \
        "export takes pending claims only, never promoted ones"
    brief = open(os.path.join(d0, f"review-brief-{b0}.md"), encoding="utf-8").read()
    assert "ADVICE" in brief and "the owner alone types the approve command" in brief
    print("ok export: deterministic bytes, pending-only selection, advisory brief")

    good = "cl-1: APPROVE: excerpt states it directly\ncl-2: UNCLEAR: thin evidence\n"
    gp = os.path.join(t0, "reply.txt")
    open(gp, "w", encoding="utf-8").write(good)
    r = run("ingest", "--request", os.path.join(d0, f"review-request-{b0}.json"),
            "--reply", gp, "--out-dir", d0)
    assert r.returncode == 0, r.stderr
    rec = json.load(open(os.path.join(d0, f"review-advice-{b0}.json"), encoding="utf-8"))
    assert rec["schema"] == "claims-review-advice-v1"
    assert rec["not_a_promote_input"] is True and rec["advisory_only"] is True
    assert [a["advice"] for a in rec["advice"]] == ["ADVISE_APPROVE", "ADVISE_UNCLEAR"]
    assert "approve cl-1" in r.stdout and "approve cl-2" not in r.stdout
    assert "APPROVE_AS_FACT" not in json.dumps(rec), "advice must never be a gate verdict"
    print("ok ingest: happy path, ADVISE_* verdicts, owner summary, no gate verdicts")

    bad_replies = [
        ("cl-1: APPROVE: ok\n", "misses cl-2"),
        ("cl-1: APPROVE: ok\ncl-2: REJECT: bad\ncl-9: APPROVE: extra\n", "unknown cl-9"),
        ("cl-1: APPROVE: ok\ncl-1: REJECT: dup\ncl-2: REJECT: bad\n", "duplicate cl-1"),
        ("cl-1: APPROVE_AS_FACT: ok\ncl-2: REJECT: bad\n", "gate verdict as reply token"),
        ("cl-1: maybe\ncl-2: REJECT: bad\n", "unparseable line"),
    ]
    for i, (text, why) in enumerate(bad_replies):
        bp = os.path.join(t0, f"bad{i}.txt")
        open(bp, "w", encoding="utf-8").write(text)
        r = run("ingest", "--request", os.path.join(d0, f"review-request-{b0}.json"),
                "--reply", bp, "--out-dir", d0)
        assert r.returncode == 2, f"{why}: expected refusal, got rc={r.returncode}"
    print("ok ingest: refuses missing/unknown/duplicate claims, gate-verdict tokens, junk")

    empty = dict(STORE, claims={}, claim_order=[])
    sp = os.path.join(t0, "empty.json")
    json.dump(empty, open(sp, "w"))
    r = run("export", "--store", sp, "--out-dir", d0)
    assert r.returncode == 1 and "no pending claims" in r.stderr
    print("ok export: empty pending set refuses cleanly")

print("3/3 claims-review-adapter suites pass")
