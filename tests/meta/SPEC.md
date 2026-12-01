# Metamorphic audit A, pre-registration v2 (AI-authored, not human-validated)
Supersedes an uncommitted v1 draft. v2 incorporates a Claude review (non-authoritative); a GPT review reply did not arrive. Reviewer points adopted are marked (R).
Target: native binary of master c731226 only. Never run: frozen understanding corpus, pinned L0 sets. No core change in this audit.
Seeds: seeds_A.txt, 41 seeds (28 th, 13 en). 8 of them also occur verbatim in tests/reader_eval.txt (a whale/bat/spider/car/birds/snakes/water and ข้าวเป็นอาหารหลัก), so they are not new text. (R) has_neg is fixed from the text before the run.
DISCLOSED PRE-REGISTRATION EXPOSURE: before this spec was written I ran 6 ad-hoc probes on the master binary: แมวเป็นสัตว์เลี้ยง (seed), A whale is a mammal. (seed), ไม่มีใครเป็นครู (seed), the first with 2 leading and trailing spaces, the first with ครับ appended, and สวัสดี (non-seed). Observed: edge spaces and ครับ gave the same triple; ไม่มีใครเป็นครู gave a POSITIVE triple ไม่มีใคร | is-a | ครู. Operator W/P/Q classifications below were set after I saw that, so those three seeds are not blind.
Pins: seeds_A.txt, run_meta.py and this SPEC.md are hashed in tests/meta/PINS.sha256 and committed before the first run.
Driver (R): fresh cwd per call; `read S` then `readings` then `quit`. The `read` goes through the REPL command parser, so an edge-space operator may test the driver, not the reader. W is therefore labelled identity-if-precondition and a diff is reported as a driver-or-reader whitespace finding, not a semantic bug. Triples compared as full (subj, pred, obj, polarity) tuples. The `(a)` label in the output is a list label, not a pattern id, so no pattern field is compared.

## Tier 0: crash/determinism (a failure is a bug by definition)
Inputs: every seed, every operator output, 200 fuzz strings, plus empty line, invalid UTF-8 bytes and a 5000-char line. (R)
Fuzz: codepoint-level edits (delete / duplicate / swap adjacent / insert) on a seed, 1-3 edits, PRNG seed 20261201, insert alphabet = the Thai letters, vowels and tone marks listed in run_meta.py ALPHA plus a b c x y z space . , and U+200B. No control characters, so no newline injection.
Checks: exit code 0, no 10 s timeout, byte-identical stdout over 2 fresh runs (cross-process only; in-session state is covered by R), every stdout line matches the line grammar in run_meta.py OKLINE or the triple line. An unmatched line is reported (it may be a grammar gap in my checker) and adjudicated.

## Tier 1: identity-if-precondition (expected: same triple set)
- W: lead1 (one leading space), trail1, both3 (three each side). Fixed variants. (R)
- M (en only): double ASCII spaces between tokens.
- R: `read S` twice in one session, then `readings`; the triple set should equal the single-read set (idempotence). (R)
A diff is reported with its field class; none of these is auto-labelled a false extraction.

## Tier 2: descriptive (no pass/fail, diff class by field)
Diff classes: same / abstains / new_triple / obj_suffix (obj = base obj + added suffix, same subj/pred/polarity) / changed:<fields among subj,pred,obj,pol>. (R)
- P (th only, 28 seeds): append ครับ / ค่ะ / นะ. Expected relation: same triple or abstain. obj_suffix is the particle-absorption failure mode. English is skipped.
- T: en: remove final '.'. th: append '.' directly (no space). No pass/fail.
- Z (en only, 13 seeds): insert U+200B right after each ASCII space (the space stays). Not replacing the space. (R)
- N: nonce object. Site rule per seed: th: replace everything after the LAST occurrence of เป็น|คือ|อยู่ที่|อยู่ใน with กรกรก (not run when the sentence contains ไม่ใช่). en: after the match of (is|are)(not)?(a|an)? / (is|are) in / (do not have|have|has)(a|an)?, replace the rest with the nonce, with the article forced to 'a' before the nonce. Seeds with no site are not run (Water can freeze; the ไม่ใช่ seed). Expected relation (equivariance): subj, pred and polarity unchanged and obj contains the nonce, or abstain. Anything else is reported as non_equivariant. The nonce is only "not in the corpora"; it is not claimed to be a non-word. Compound-object collapse changes what is replaced and is a known confound. (R)
Dropped: D (digits; no seed has digits) and NFC/NFD. Not run, not claimed. (R)

## Semantic diagnostics (flag for manual adjudication, never auto-fail)
S1 span: normalize raw and triple text by lowercasing and removing ASCII whitespace, ZWSP, ZWNJ, ZWJ, BOM. Pass iff some occurrence of subj precedes an occurrence of obj with no overlap (subj end <= obj start). (R) Run on base and every mutant. S1 does not check the predicate; predicate stability is covered by the field-level classes above.
S2 polarity, on base only. has_neg=y: flag `abstain` (silent drop), `positive_only`, `mixed`. has_neg=n: flag any negative triple. Bucket Q (reported without expectation, quantifier / non-copular negation): ไม่มีใครเป็นครู, น้ำแข็งไม่ใช่ของเหลว. (R)
Cross-mutant polarity: if a mutant yields the same (subj, pred, obj) set as base but a different polarity set, flag it. (R)

## Adjudication rubric (fixed now) (R)
Allowed explanations: case folding; kept articles; stripped terminator or particle where the triple is otherwise equal; whitespace. Every other difference is `unexplained` by default; I may move it to a named class only with a stated reason. Adjudicator is the AI author; no human validation.

## Reporting and claims
Counts only (denominators differ per operator: P 28, Z 13, M 13, T 41, N per site rule). No rates and no precision/recall (there are no gold triples). Claims allowed: observed behavior of the master binary on these 41 seeds, these operators and these 200 fuzz strings. Not claimed: correctness, false-extraction rate, robustness, Thai coverage beyond simple copular and locative sentences. The audit closes when all tiers and diagnostics have run and every flag is adjudicated; no stop rule depends on the number of findings. Set B is a new spec version if written; it is not part of this spec.

## Amendment v2.1 (after the first run, disclosed)
The first run (runner sha f5c6b2b2...) executed all tiers; Tier 0, W, M, R, T, P, Z results are final from that run. The en N operator in v2 had an implementation bug (it produced ill-formed sentences such as "A wa zorkblat." and treated "is in" as "is"); I saw those outputs. v2.1 replaces only the en site rule with ordered rules (is/are in; do not have/have/has; is/are (not)). Th N is unchanged. The rerun is the whole runner; unchanged operators must give identical results, which is checked. Both result files are kept. The first-run en N results are void and are not reported as findings.
