#!/usr/bin/env python3
"""Claims review adapter (W1 contract section 8 transport): carries pending
claims to an external reviewer (GPT family) and carries the review back as
ADVICE. Advisory only: the adapter never writes APPROVE_AS_FACT, never
touches the agent store, and never promotes anything. Promotion stays the
owner's `approve cl-N` at the repl, per the W1 promote gate.

    python3 scripts/claims-review-adapter.py export \\
        --store agent-memory.json --out-dir reviews/
    python3 scripts/claims-review-adapter.py ingest \\
        --request reviews/review-request-<batch>.json \\
        --reply gpt-reply.txt --out-dir reviews/

export reads the repl's agent-memory.json, takes every claim still in
status "claim", and writes a deterministic review request (JSON) plus a
paste-ready brief (Markdown) for the reviewer. No clock, no randomness:
the batch id is a content hash, so the same pending set always produces
the same request bytes.

ingest parses the reviewer's reply (one line per claim:
"cl-N: APPROVE|REJECT|UNCLEAR: reason"), validates it covers exactly the
requested claims, and writes an advice record whose verdicts are
ADVISE_* values - structurally not promote-gate inputs. It prints an
owner-facing summary naming, for each claim, the advice and the exact
approve command only the owner may type.
"""
import argparse
import hashlib
import json
import re
import sys

REQUEST_SCHEMA = "claims-review-request-v1"
ADVICE_SCHEMA = "claims-review-advice-v1"
VERDICTS = {"APPROVE": "ADVISE_APPROVE", "REJECT": "ADVISE_REJECT",
            "UNCLEAR": "ADVISE_UNCLEAR"}
REPLY_LINE = re.compile(r"^(cl-\d+)\s*:\s*(APPROVE|REJECT|UNCLEAR)(?=[\s:]|$)\s*:?\s*(.*)$")

BRIEF_HEADER = """# Claim review request (advisory only)

You are the GPT-family reviewer for a small symbolic agent's claim store.
The agent read text its owner gave it and stored the propositions below
as UNVERIFIED claims. They are not facts and are never presented as
plain truth.

For each claim, judge only: does the excerpt support the proposition,
is it a sane positive statement of fact, and does it look free of
private data (emails, phone numbers, id numbers)?

Reply with exactly one line per claim, no other text:

    cl-N: APPROVE: short reason
    cl-N: REJECT: short reason
    cl-N: UNCLEAR: short reason

Your verdicts are ADVICE to the human owner. Nothing you say promotes a
claim; the owner alone types the approve command. If anything looks
private, contradictory or thin, say REJECT or UNCLEAR and say why.

Claims under review:
"""


def _canon(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))


def _pending_claims(store):
    claims = store.get("claims", {})
    order = store.get("claim_order", sorted(claims))
    out = []
    for cid in order:
        c = claims[cid]
        if c.get("status") != "claim":
            continue
        out.append({
            "id": cid,
            "key": c.get("key", ""),
            "value": c.get("value", ""),
            "source_id": c.get("source_id", ""),
            "kind": c.get("kind", ""),
            "locator": c.get("locator", ""),
            "excerpt": c.get("excerpt", ""),
        })
    return out


def cmd_export(args):
    store = json.load(open(args.store, encoding="utf-8"))
    pending = _pending_claims(store)
    if not pending:
        print("no pending claims; nothing to review", file=sys.stderr)
        return 1
    batch = "cr-" + hashlib.sha256(_canon(pending).encode("utf-8")).hexdigest()[:12]
    request = {
        "schema": REQUEST_SCHEMA,
        "batch": batch,
        "advisory_only": True,
        "claims": pending,
    }
    req_path = f"{args.out_dir}/review-request-{batch}.json"
    brief_path = f"{args.out_dir}/review-brief-{batch}.md"
    with open(req_path, "w", encoding="utf-8") as f:
        json.dump(request, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")
    lines = [BRIEF_HEADER]
    for c in pending:
        lines.append(f"- {c['id']}: {c['key']} - {c['value']}")
        lines.append(f"  source: {c['locator']} ({c['kind']}); excerpt: {c['excerpt']!r}")
    with open(brief_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"batch {batch}: {len(pending)} pending claims")
    print(f"request: {req_path}")
    print(f"brief:   {brief_path}")
    return 0


def _parse_reply(text, want_ids):
    advice = {}
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        m = REPLY_LINE.match(line)
        if not m:
            raise ValueError(f"unparseable reply line: {line[:80]!r}")
        cid, verdict, reason = m.group(1), m.group(2), m.group(3).strip()
        if cid not in want_ids:
            raise ValueError(f"reply names unknown claim {cid}")
        if cid in advice:
            raise ValueError(f"reply covers {cid} twice")
        advice[cid] = {"claim_id": cid, "advice": VERDICTS[verdict],
                       "reason": reason}
    missing = [cid for cid in want_ids if cid not in advice]
    if missing:
        raise ValueError(f"reply misses claims: {', '.join(missing)}")
    return [advice[cid] for cid in want_ids]


def cmd_ingest(args):
    request = json.load(open(args.request, encoding="utf-8"))
    if request.get("schema") != REQUEST_SCHEMA:
        raise ValueError("not a claims-review-request-v1 file")
    want_ids = [c["id"] for c in request["claims"]]
    reply_text = open(args.reply, encoding="utf-8").read()
    advice = _parse_reply(reply_text, want_ids)
    req_bytes = _canon(request).encode("utf-8")
    record = {
        "schema": ADVICE_SCHEMA,
        "batch": request["batch"],
        "request_sha256": hashlib.sha256(req_bytes).hexdigest(),
        "reviewer": {"family": "gpt",
                     "note": "advisory review only; not a promote-gate input"},
        "advisory_only": True,
        "not_a_promote_input": True,
        "advice": advice,
        "advice_sha256": hashlib.sha256(
            _canon(advice).encode("utf-8")).hexdigest(),
    }
    out_path = f"{args.out_dir}/review-advice-{request['batch']}.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(record, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")
    claims = {c["id"]: c for c in request["claims"]}
    print(f"advice record: {out_path}")
    print("advisory only - nothing was promoted. Owner review summary:")
    for a in advice:
        c = claims[a["claim_id"]]
        print(f"  {a['claim_id']}: {a['advice']} - {a['reason']}")
        print(f"      claim: {c['key']} - {c['value']}")
        if a["advice"] == "ADVISE_APPROVE":
            print(f"      if you agree, you may type: approve {a['claim_id']}")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    pe = sub.add_parser("export")
    pe.add_argument("--store", required=True)
    pe.add_argument("--out-dir", required=True)
    pe.set_defaults(fn=cmd_export)
    pi = sub.add_parser("ingest")
    pi.add_argument("--request", required=True)
    pi.add_argument("--reply", required=True)
    pi.add_argument("--out-dir", required=True)
    pi.set_defaults(fn=cmd_ingest)
    args = ap.parse_args()
    try:
        return args.fn(args)
    except (ValueError, KeyError, json.JSONDecodeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
