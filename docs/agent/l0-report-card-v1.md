# L0 report card v1

Label: AI-authored / not human-validated. Baseline before any L1 work; three separate tracks, never one blended score.
Binary: fd37f5a89e6aa38a

## 1. Mechanics (sentence to triple, triple + polarity)

| set | P | R | F1 | false-extraction fixtures |
|---|---|---|---|---|
| reader_eval.txt (IN-SAMPLE, patterns were built on it) | 1.0 | 1.0 | 1.0 | 0 |
| mechanics-heldout-v1 (HELD-OUT) | 1.0 | 1.0 | 1.0 | 0 |
| held-out en | 1.0 | 1.0 | 1.0 | |
| held-out th | 1.0 | 1.0 | 1.0 | |

## 2. Understanding (frozen Thai eval, class match from reply opening)

Build: r5-final. Parse rate = turns not answered "ไม่เข้าใจ". Wrong-parse = a parsed reply of the wrong class (incl. answering when it should abstain). Class match does NOT prove the content is right.

| category | turns | parse rate | class match | unparsed | honest abstain miss | wrong answer | wrong class |
|---|---|---|---|---|---|---|---|
| ALL | 90 | 0.8 | 61 | 18 | 3 | 5 | 3 |
| ambiguity | 8 | 0.375 | 1 | 5 | 0 | 0 | 2 |
| contradiction | 10 | 1.0 | 10 | 0 | 0 | 0 | 0 |
| correction | 16 | 0.938 | 12 | 1 | 2 | 0 | 1 |
| forget | 23 | 0.826 | 17 | 4 | 0 | 2 | 0 |
| recall | 10 | 0.8 | 7 | 2 | 1 | 0 | 0 |
| teach | 15 | 0.8 | 12 | 3 | 0 | 0 | 0 |
| unknown | 8 | 0.625 | 2 | 3 | 0 | 3 | 0 |

## 3. Knowledge (Thai QA, answer / wrong / abstain)

| split | n | answer correct | abstain ok (never taught) | abstain miss | wrong | unparsed |
|---|---|---|---|---|---|---|
| dev | 9 | 6 | 3 | 0 | 0 | 0 |
| heldout | 11 | 10 | 1 | 0 | 0 | 0 |

Small n (16 scenarios, doc-level split by sha256 parity). Treat as a smoke baseline, not a benchmark.

## Integrity

- frozen/pinned files unchanged vs manifest: True
- doc-level split mismatches: 0 of 16 items
- held-out verbatim hits in frozen corpus, dev set or sources: 0
- held-out named-entity hits: 0

Limits: all sets are AI-authored and not human-validated; no L1 claim should rest on them alone.
