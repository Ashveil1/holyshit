# Language-lane request: a fast word-set primitive (AI-authored, not human-validated)

## Why
hs ai needs Thai word segmentation (L1.1 uses only a carrier-lexicon boundary check; L2 retrieval uses character bigrams because of this gap). A real lexicon segmenter needs membership tests over a ~58k-word list (PyThaiNLP words_th.txt, CC0-1.0).

## Measured problem
- A native dict of ~58k entries costs about 3 s at startup and lookups are superlinear in practice.
- The hosted interpreter hung while probing a 58k-word list.
- Hence a full segmenter is infeasible with `dict`/`list` today.

## Request (smallest useful surface)
1. `wordset_load(path)` -> handle. Reads a UTF-8 file, one word per line. Built once, hashed (open addressing), O(n) build.
2. `wordset_has(handle, s)` -> bool, O(len(s)).
3. `wordset_longest_prefix(handle, s, start)` -> length of the longest word that is a prefix of s at char offset `start`, or 0. Same char-vs-byte model as the rest of the language (document which).
4. Must exist on the interp route, the IR subset (so core.holy can use it) and the native x64 route, or be explicitly repl-only.

## Acceptance
- 58k words load in under 200 ms native.
- A `wordset_longest_prefix` loop segments a 10k-character Thai paragraph in under 50 ms.
- Byte-identical results across routes.

## What hs ai would do with it
Replace the carrier-lexicon boundary check with maximal matching and use word tokens in L2 ranking. No frequency table, no reranker (both stay parked). Measure on the frozen held-out sets in tests/l0 and tests/l2 before and after.
