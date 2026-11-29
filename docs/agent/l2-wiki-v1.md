# L2: read Wikipedia articles into source-attributed readings (v1)

AI-authored / not human-validated. Questions, gold answers and the article split were written by the AI lane.

## What it does
- `scripts/wiki-fetch.py`: polite fetch of explicit article titles from the Simple English and Thai Wikipedia API (identifying User-Agent, 1 request/s, disk cache that is never re-fetched, max 20 articles per run, revision id recorded, no crawling). Text is CC BY-SA 4.0; the cache is gitignored, the pinned manifest records title, revid, url, sha256. In-language `agent/fetch.holy` is plain http only and Wikipedia is https-only, so the network step is this script; the agent reads the text as DATA.
- `read article <lang> <revid> <lineage> <title>: <text>` (paragraphs separated by ` /// `): units stored as UNVERIFIED readings in `wiki-memory.json` (persisted, reloaded by a fresh process). The same text, headings dropped, goes through `read corpus`, so W1 claims / `approve` apply unchanged. Nothing is written to facts.
- Questions (Thai interrogatives, `?`, English wh-words) are answered by extractive retrieval: character-bigram overlap weighted by rarity across loaded articles, a lead-section prior, a numeric-answer prior for how-many/when questions, and restriction to the article whose title the question names. The reply quotes the best unit plus the next one, names the article and revision, and is labeled unverified. Below a raw-coverage floor it abstains.

## Measured (native binary, frozen question sets)
See `tests/l2/`. v1: 10 articles, doc-level split by sha256 parity (22 heldout + 7 dev questions). v2: 8 fresh articles (31 questions) chosen after v1 failures were analysed and frozen before tuning on them.

## Limits (honest)
- It is retrieval, not reading comprehension: no reasoning, no unit conversion, no multi-sentence synthesis.
- Abstention is crude: raw coverage does not separate answerable from unanswerable questions cleanly, so some answerable questions abstain and wording of the question matters.
- While articles are loaded, question-like lines go to the article path, not to the taught-fact path (a taught-fact question gets an article answer or an abstain).
- Unspaced Thai uses character bigrams, not word segmentation (L1.1 boundary check is not used here).
- The v1 held-out set was used for failure analysis and light tuning after the first run, so it is now a dev set; only v2 is a clean held-out number.

## Calibration pass (v2 of the answerer) and v3 held-out
- Dev set for calibration = v1 + v2 + a 14-question no-title dev set (tests/l2/questions-dev-notitle.json). Raw coverage and absent-term share do not separate answerable from unanswerable questions (precision of answered stays ~0.65 for any floor 400-550). The floor was raised 400 -> 450 to prefer abstaining over wrong answers (about -5 correct, -4 wrong on dev). Thai unit merge 40 was tried and was worse than 60 (kept 60).
- v3 fresh held-out (8 articles, 30 questions, 7 unanswerable, 8 answerable no-title), frozen before calibration and run once: baseline R9 0 correct, 4 mis-taught, 19 abstain-miss, 7 abstain-ok; L2 12 correct, 8 abstain-miss, 3 wrong, 7/7 unanswerable abstain. No-title answerable (8): 4 correct, 2 abstain-miss, 2 wrong.
- Strict scoring note: one "wrong" (Ubon festival) quotes the right sentence but the gold word is the article title, which the scorer excludes; another (Ubon area rank) quotes a different sentence of the same article that says rank 5 while the lead says rank 4.
