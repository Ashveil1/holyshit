# L0 report card v1

Label: AI-authored / not human-validated. Baseline before any L1 work; three separate tracks, never one blended score.
Binary: fcf3214664f1a3b7

## 1. Mechanics (sentence to triple, triple + polarity)

| set | P | R | F1 | false-extraction fixtures |
|---|---|---|---|---|
| reader_eval.txt (IN-SAMPLE, patterns were built on it) | 0.981 | 1.0 | 0.99 | 1 |
| mechanics-heldout-v1 (HELD-OUT) | 0.966 | 1.0 | 0.982 | 1 |
| &nbsp;&nbsp;heldout-v1 en | 1.0 | 1.0 | 1.0 | |
| &nbsp;&nbsp;heldout-v1 th | 0.875 | 1.0 | 0.933 | |
| mechanics-heldout-v2 (harder) (HELD-OUT) | 0.95 | 0.905 | 0.927 | 1 |
| &nbsp;&nbsp;heldout-v2 en | 0.929 | 1.0 | 0.963 | |
| &nbsp;&nbsp;heldout-v2 th | 1.0 | 0.75 | 0.857 | |
| mechanics-v3 (post-L1.1 spec set) (HELD-OUT) | 1.0 | 1.0 | 1.0 | 0 |
| &nbsp;&nbsp;v3 th | 1.0 | 1.0 | 1.0 | |

Misses in mechanics-heldout-v2 (harder) (gold triples not produced):
- ลำไยเป็นผลไม้ -> ลำไย/is-a/ผลไม้/pos
- ค้างคาวเป็นสัตว์เลี้ยงลูกด้วยนม. ลำไยเป็นผลไม้ -> ลำไย/is-a/ผลไม้/pos

Corrected-gold view (two obsolete "unmatched" fixtures relabelled via tests/l0/mechanics-corrected-gold-v1.txt; frozen/pinned files untouched):

| set | P | R | F1 | false-extraction fixtures |
|---|---|---|---|---|
| in_sample (corrected gold) | 1.0 | 1.0 | 1.0 | 0 |
| heldout-v1 (corrected gold) | 1.0 | 1.0 | 1.0 | 0 |

## 2. Understanding (frozen Thai eval, class match from reply opening)

Build: l11. Parse rate = turns not answered "ไม่เข้าใจ". Wrong-parse = a parsed reply of the wrong class (incl. answering when it should abstain). Class match does NOT prove the content is right.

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
