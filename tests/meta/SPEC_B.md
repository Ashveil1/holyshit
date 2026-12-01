# Audit B pre-registration v1 (AI-authored, not human-validated; diagnostic only)
Targets (native binaries, no core change): (a) master c731226 (/tmp/repl-cur); (b) held experimental candidate = hsai-neg c9be3e7 (v14 polarity repair, /tmp/repl-neg). The candidate is not an approved stack; v16b/#521 is withdrawn and not included. Never run: frozen understanding corpus, pinned L0 sets.
Seeds: seeds_B.txt, 40 hand-written sentences (25 th, 15 en) over negator positions: pred-neg, quantifier prefix/mid/other, neg adverbs, object-side negation, relative clauses, embedded negation, double negation, name-like, and 5 plain controls. Not independent and not blind: I authored them knowing F1 and the earlier v14/v16 probes, and several seeds (quant-prefix/mid, ไม่เคยมีใคร, ไม่ใช่ว่าไม่มีใคร, relative-subj, name-like) are variants of cases I saw. Written before any B run, and hashed in PINS_B.sha256 before the first run.
Seed class cls: y = main assertion is negated; n = no negation; r = negator only inside a relative clause, main assertion positive (reported, no expectation). Declared from the text before the run.
Per input (base, +ครับ for th, 3 spaces each side, th ZWSP after the last เป็น): two fresh-cwd runs, `read S` then `readings` then `quit`.
Invariants (fixed now):
- T0: rc 0, no timeout, identical stdout over 2 runs, every line matches OKLINE/triple grammar.
- I1: cls=y and ANY positive triple -> flag (an abstention or a negative triple is allowed; it is not judged correct). Semantics: a flag means "a positive triple was emitted for a sentence whose main assertion I declared negated", not a proven false extraction until adjudicated.
- I2: cls=n and any negative triple -> flag.
- S1: span check as in spec A.
Outputs: counts per category x binary, plus the flagged inputs listed verbatim, plus the diff between (a) and (b) per input (same / only-a / only-b). Not reported: rates, correctness, precision/recall. The adjudicator is the AI author. Not a merge gate. Failure classes are named after the run only by structure (negator position), not by word.
Next step after the run: one design consult on the highest-count failure class, not a patch.
