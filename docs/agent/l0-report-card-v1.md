# L0 report card v1

Label: AI-authored / not human-validated. Baseline before any L1 work; three separate tracks, never one blended score.
Binary: b4df3b393a14ace5

## 1. Mechanics (sentence to triple, triple + polarity)

| set | P | R | F1 | false-extraction fixtures |
|---|---|---|---|---|
| reader_eval.txt (IN-SAMPLE, patterns were built on it) | 1.0 | 1.0 | 1.0 | 0 |
| mechanics-heldout-v1 (HELD-OUT) | 1.0 | 1.0 | 1.0 | 0 |
| &nbsp;&nbsp;heldout-v1 en | 1.0 | 1.0 | 1.0 | |
| &nbsp;&nbsp;heldout-v1 th | 1.0 | 1.0 | 1.0 | |
| mechanics-heldout-v2 (harder) (HELD-OUT) | 0.933 | 0.667 | 0.778 | 1 |
| &nbsp;&nbsp;heldout-v2 en | 0.929 | 1.0 | 0.963 | |
| &nbsp;&nbsp;heldout-v2 th | 1.0 | 0.125 | 0.222 | |

Misses in mechanics-heldout-v2 (harder) (gold triples not produced):
- โลมาปากขวดเป็นสัตว์เลี้ยงลูกด้วยนม -> โลมาปากขวด/is-a/สัตว์เลี้ยงลูกด้วยนม/pos
- ลำไยเป็นผลไม้ -> ลำไย/is-a/ผลไม้/pos
- แมงมุมไม่เป็นแมลง -> แมงมุม/is-a/แมลง/neg
- หัวหินอยู่ประเทศไทย -> หัวหิน/is-in/ประเทศไทย/pos
- โรงเรียนคือสถานที่เรียนหนังสือ -> โรงเรียน/means/สถานที่เรียนหนังสือ/pos
- ค้างคาวเป็นสัตว์เลี้ยงลูกด้วยนม. ลำไยเป็นผลไม้ -> ค้างคาว/is-a/สัตว์เลี้ยงลูกด้วยนม/pos; ลำไย/is-a/ผลไม้/pos

## 2. Understanding (frozen Thai eval, class match from reply opening)

Build: r8. Parse rate = turns not answered "ไม่เข้าใจ". Wrong-parse = a parsed reply of the wrong class (incl. answering when it should abstain). Class match does NOT prove the content is right.

| category | turns | parse rate | class match | unparsed | honest abstain miss | wrong answer | wrong class |
|---|---|---|---|---|---|---|---|
| ALL | 90 | 0.989 | 81 | 1 | 4 | 0 | 4 |
| ambiguity | 8 | 0.875 | 5 | 1 | 0 | 0 | 2 |
| contradiction | 10 | 1.0 | 10 | 0 | 0 | 0 | 0 |
| correction | 16 | 1.0 | 13 | 0 | 2 | 0 | 1 |
| forget | 23 | 1.0 | 23 | 0 | 0 | 0 | 0 |
| recall | 10 | 1.0 | 8 | 0 | 2 | 0 | 0 |
| teach | 15 | 1.0 | 15 | 0 | 0 | 0 | 0 |
| unknown | 8 | 1.0 | 7 | 0 | 0 | 0 | 1 |

## 3. Knowledge (Thai QA, answer / wrong / abstain)

| split | n | answer correct | abstain ok (never taught) | abstain miss | wrong | unparsed |
|---|---|---|---|---|---|---|
| v1 / dev | 9 | 6 | 3 | 0 | 0 | 0 |
| v1 / heldout | 11 | 10 | 1 | 0 | 0 | 0 |
| v2 (harder) / dev | 7 | 6 | 0 | 0 | 1 | 0 |
| v2 (harder) / heldout | 17 | 14 | 3 | 0 | 0 | 0 |
| v3 (R8 targets, written after R8 frames existed) / dev | 7 | 4 | 3 | 0 | 0 | 0 |
| v3 (R8 targets, written after R8 frames existed) / heldout | 3 | 2 | 1 | 0 | 0 | 0 |

Small n (28 scenarios, doc-level split by sha256 parity). Treat as a smoke baseline, not a benchmark.

## Integrity

- frozen/pinned files unchanged vs manifest: True
- doc-level split mismatches: 0 of 32 items
- held-out verbatim hits in frozen corpus, dev set or sources: 0
- held-out named-entity hits: 0

Limits: all sets are AI-authored and not human-validated; no L1 claim should rest on them alone.
