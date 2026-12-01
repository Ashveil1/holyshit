# L1.1 carrier collision: findings and rejected approach
AI-authored / not human-validated. Sample evidence only.

## Problem
Lexicon carrier `เป็นผล` hides every unspaced `Xเป็นผลไม้` ("X is a fruit"): a false
negative. Same shape of collision exists for other carriers (e.g. `เป็นต้น` vs
`เป็นต้นไม้`, `ไม้เป็น` vs `ผลไม้เป็นอาหาร`). The ~6,900-pair inventory figure is
withdrawn: the pinned lexicon source (sha256 35f65d43...) is not in the repo and
the copy tried had a different sha.

## Rejected approach
A scoped exception (cancel `เป็นผล` before `ไม้` for "structurally complete"
subjects) was prototyped (commits 58b9ef1, e3bc19a; not merged). It fixed the
fruit cases but a differential against master showed NEW false extractions:
- object swallows particles: ผลไม้ไหม/หรือไม่ (fixable), ผลไม้ครับ/มาก/เหมือนกัน
- verb-prefixed subjects: ผมกินส้ม, ฝนตกหนัก as the subject
- clause prefixes: ถ้าส้ม, เพราะส้ม, ทำไมส้ม, เขาบอกว่าส้ม (fixable by veto list)
- pronoun/abstract-noun subjects (เขาเป็นผลไม้), parity with existing ครู behavior
Most failures belong to a general class already present on master for other
objects (subject boundary + object boundary are not modeled). Veto lists only
chase instances. Decision: withdrawn; sampled gains do not outweigh known new
false extractions.

## Not claimed
No grammatical understanding; no pinned inventory; no change to frozen behavior.
