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
