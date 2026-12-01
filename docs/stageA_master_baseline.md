# Stage A: master baseline on template fixtures (c731226)
AI-authored templates, not real text, not human-labelled. All figures are dev/exposed results.
Raw per-sentence output: stageA_master_baseline.json (from tests/stageA/run_baseline.py).

Terminology: "template-target mismatch" = the extracted (S,O) differs from the template's clean (S,O).
It is NOT shown to be a false extraction or a false fact. A relative clause (สัตว์ที่หวาน) may be a
valid narrower fact, some suffixes change scope, questions are not assertions. No precision claim
is made.

How candidates are made: the extractor has no tokenizer or segmenter. It finds a relation word
by substring and takes the text before it as candidate S and the text after it as candidate O
(agent/core.holy `_thai_unspaced`). Nothing here establishes token boundaries.

Counts (727 sentences):
- 48 plain pos templates: 48 match the template target (24 dev, 24 exposed family).
- 672 marker sentences (360 dev, 312 exposed family): 72 match the target (ครับ/ค่ะ/นะ cases),
  600 are template-target mismatches (288 dev, 312 exposed family). By class: obj-suffix 144,
  question 120, relative 96, subj-prefix 240 (these 600 include the exposed family).
- 7 legit-edge controls (words that merely contain a marker string): 5 match, 2 give no extraction
  (นี่เป็นที่ดิน, นั่นเป็นที่พัก); these two already give no extraction on master for another reason.

The "heldout" family is exposed (it shaped the design): regression coverage only; no unseen
assessment set exists.
