# hs ai: language module + cortex

Design note with numbers. Status: draft for Ash, AI-authored, not human-validated.
Date 2026-12-12. Supersedes the "no neural network at all" framing for this track
(Ash's call, 12-12): a small transformer for language, a deterministic planner for
thinking, nothing else for now.

The plan in one line: the language module speaks and parses, the cortex decides and
checks. The LM never decides, the cortex never writes prose.

---

## 1. The constraint that decides everything: 4 GB

Target machine (from memory, `/memory/entities/people/ash.md`): HP Pavilion Gaming
15-ak007tx, i7-6700HQ (4 cores / 8 threads), DDR4-2133 dual channel (~34 GB/s peak),
GTX 950M (2 GB, no useful acceleration for this), **4 GB RAM**, 256 GB SSD.

| line item | Windows 10/11 | minimal Arch + hs shell |
|---|---|---|
| OS resident at idle | 2.0-2.5 GB planning figure | 0.3-0.5 GB |
| left for the agent | ~1.3-1.7 GB | ~3.3 GB |
| minus process/runtime overhead | ~0.2 GB | ~0.2 GB |
| **usable for weights + KV cache** | **~1.1-1.5 GB** | **~3.0 GB** |

Windows 11 idle is reported at ~2.5-4 GB on 16/32 GB machines (RigSight,
https://rigsight.app/blog/how-much-ram-does-windows-11-use), and independent
old-hardware tests compare idle RAM across Windows 10/11 and lightweight Linux on
refurbished machines (PrestoMyPC, https://www.prestomypc.com/benchmarks/windows-10-esu-vs-windows-11-25h2-vs-lightweight-linux/).
On a 4 GB box the real number has to be measured once on his laptop; until then the
1.1-1.5 GB figure is the planning budget and every number below is sized to fit it.

## 2. Parameter budget once quantised

Q4_K_M is about 0.61 GB per 1B parameters (llama.cpp quantize README: Llama 3.1 8B = 32.1 GB -> 4.9 GB,
https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/quantize/README.md).

| model | params | Q4_K_M weights | + KV (2k ctx, GQA 4 kv heads, fp16) | fits Windows budget |
|---|---|---|---|---|
| SmolLM2-135M class | 135M | 0.08 GB | ~0.03 GB | yes, with room to spare |
| SmolLM2-360M class | 360M | 0.22 GB | ~0.07 GB | yes |
| Qwen2.5-0.5B class | 0.5B | 0.31 GB | ~0.10 GB | yes |
| 1B class | 1.0B | 0.61 GB | ~0.15 GB | marginal |
| 1.7B class | 1.7B | 1.05 GB | ~0.25 GB | only on a minimal OS, short context |

KV cache = 2 x layers x kv_heads x head_dim x ctx x 2 bytes. Halve it with 4 kv heads,
double it with a 4k context, so context length is a real knob, not a detail.

**Verdict:** the honest band is a dense model of 300M-1B at Q4. Anything above 1.7B is
not a 4 GB design.

## 3. What that budget costs in quality (published numbers)

Zero-shot / Instruct numbers from the model cards:

| metric | SmolLM2-135M-Instruct | SmolLM2-360M-Instruct | Qwen2.5-0.5B-Instruct |
|---|---|---|---|
| MMLU (cloze) | 29.3 | 32.8 | 31.7 |
| HellaSwag | 40.9 | 52.1 | 48.0 |
| ARC (avg) | 37.3 | 43.7 | 37.3 |
| IFEval (avg) | 29.9 | 41.0 | 31.6 |
| MT-Bench | 1.98 | 3.66 | 4.16 |
| GSM8K (5-shot) | n/a (base 1.4) | 7.43 | 26.8 |

Sources: https://huggingface.co/HuggingFaceTB/SmolLM2-360M-Instruct ,
https://huggingface.co/HuggingFaceTB/SmolLM2-135M (base table).

Read it honestly:
- 135M -> 360M roughly doubles instruction following (IFEval 29.9 -> 41.0, MT-Bench
  1.98 -> 3.66) but moves MMLU by ~3 points. **The budget buys fluency and obedience,
  not knowledge.**
- GSM8K stays at 1-7% for both SmolLM2 sizes: arithmetic is not there. The cortex must
  do every calculation deterministically; the LM must never be the calculator.
- This is the argument for keeping the taught-fact store exactly where it is. The LM is
  a mouth and an ear, not the memory.

## 4. MoE reality

Total expert parameters are resident in RAM; only the routed experts are active per
token. At 4 GB that means the memory cost is the whole MoE, so the question is whether
spending RAM on experts beats spending it on a denser model.

Evidence at our scale says no. A tiny-scale controlled study (dense vs Mixtral-style
MoE, identical recipe, <25M params, https://arxiv.org/abs/2605.13769) found MoE better
than dense at **matched active** parameters (val loss 1.5788 vs 1.6545, a 0.0758 gap in
MoE's favour) but **worse than dense at matched total** stored capacity (1.5608 dense,
a 0.0180 gap in dense's favour).

**Recommendation: dense for v1.** MoE is a design for machines that can hold 8-16 GB of
experts; at 4 GB it trades away exactly the capacity we do not have. Revisit only if the
target moves to 8 GB+.

## 5. MTP (multi-token prediction)

MTP trains an extra small head to predict the next-next token(s) at each position
(DeepSeek-V3, section 2.2, https://arxiv.org/abs/2412.19437). Two separate benefits:
denser training signal, and a draft for speculative decoding at inference.

At this scale:
- **Cost:** roughly one extra small block, i.e. +5-10% parameters and a longer step
  (estimate; must be measured in the first training run, not assumed).
- **Benefit at inference:** only real if we implement self-speculative decoding and the
  draft is accepted often. Decode on this laptop is memory-bandwidth bound, so each
  accepted draft token skips a full weight read; at 60-80% acceptance that is a
  meaningful 1.3-1.8x, at 30% it is a loss.
- **Benefit to quality:** DeepSeek reports it as a data-efficiency gain at their scale;
  nothing in the small-model literature says it rescues a 300M model's knowledge.

**Recommendation:** train with the MTP head (cheap, may densify the signal), ship the
draft path only if measured acceptance on our own data clears ~0.6. Do not count MTP as
a quality lever in the plan.

## 6. Compute reality inside holyshit (measured today)

The language module cannot run as .holy loops. Measured on the dev box, an 8M
multiply-add loop (`/tmp/mac.holy`):

| route | wall time | MACs/s |
|---|---|---|
| `interp.py` (reference) | 29.1 s | 0.27 M/s |
| native gcc build (`hs.py build`) | 0.111 s | 72 M/s |

A 135M-parameter model needs about 2 x params = 270M MACs per token. At 72 M MACs/s
that is **~3.7 s per token** in native .holy and ~1000 s per token in the interpreter.
Even allowing 2-3x for his faster CPU, native .holy scalar loops are 100-1000x too slow
for a transformer. The gap is SIMD and threading, not the language.

**The C FFI path was measured the same day and it works.** Same dense matmul written in
C (`gemm.c`, a plain i-k-j double loop, gcc -O2 through `hs.py build`) called from .holy
with `extern from "gemm.c"`:

| route | work | wall time | MACs/s |
|---|---|---|---|
| interp .holy loop | 8M | 29.1 s | 0.27 M/s |
| native .holy loop | 8M | 0.111 s | 72 M/s |
| native + C FFI | 134M | 0.035 s | ~3,800 M/s |
| native + C FFI | 453M | 0.112 s | ~4,050 M/s |

So the FFI is ~56x the .holy scalar loop and puts a 135M model at roughly **15 tokens/s**
single-threaded (270M MACs/token at 4 GMAC/s) and a 360M at ~5.6 tokens/s, before
threading. The same `extern` call also ran under the interpreter (identical checksum),
so the split can be developed in interp and shipped native.

Caveat: that is a dense fp64 GEMM, not a quantised int4 kernel with a KV cache. It
proves the mechanism and gives the ceiling; ggml is what turns it into a real LM runtime
(int4 weights, fused attention, threads).

**Therefore:** the language module runs through a C matmul path: holyshit's C FFI calling
compiled C directly, and in production ggml/llama.cpp kernels, keeping the model inside
the OS. (b) a separate C process over a pipe is the fallback if the FFI cannot carry the
buffers we need. (a) matches "agent inside the OS" and is now proven at the call level.

## 7. The cortex

Not a second transformer: two models guessing cannot tell which one is wrong. It is a
deterministic best-first search over a small, inspectable state space, in .holy, with no
matmuls (cheap enough to run on this laptop by a wide margin).

**State:** `(goal, relevant facts, pending question, unresolved referents, turn budget,
last move)`.

**Operators:** `answer_from_fact`, `ask_clarify`, `acknowledge_teach`, `refuse_unknown`,
`correct_fact`, `retrieve`, `render_only`.

**Scoring:** `score = w1*expected_information_gain + w2*goal_progress - w3*turn_cost -
w4*wrong_claim_risk`, every term computed from the fact store and the dialogue state and
printed in the trace. Deterministic: no sampling, fixed tie-break order, and every node
carries its score components so a bad move can be explained rather than guessed at.

**What it buys:** the same property Stockfish gives chess. The plan is searchable and
auditable; when the agent answers badly you can see which operator won and why.

## 8. Interpretation: the other half of the language module

Ash's constraint (12-12): the two parts always work as a pair. Language
interprets input into the cortex's state, the cortex thinks, language emits. The
LM therefore has two jobs, and both are checked.

On input the LM emits a structured frame, not prose:

```json
{"intent": "teach|ask_is_a|ask_has|ask_where|correct|forget|smalltalk|unparsed",
 "subject": {"text": "อีกา", "lang": "th"},
 "object":  {"text": "นก",  "lang": "th"},
 "relation": "is-a|has|is-in|means|none",
 "polarity": "pos|neg",
 "confidence": 0.0,
 "alternatives": [{"intent": "ask_is_a", "confidence": 0.0}],
 "unresolved": ["มัน"]}
```

Rules that make the frame usable:
- Slots carry the **surface text verbatim**. The LM never normalises a name into a
  different name; the cortex resolves against the fact store and can always see what
  the user actually typed.
- `confidence` is calibrated, not a softmax dump. It is measured against a held-out
  labelled set (expected calibration error, reported per language), and the threshold
  that routes to `ask_clarify` is chosen from that measurement.
- Anything the LM cannot bind goes in `unresolved` (pronouns, ellipsis, missing slots).
  Low confidence with an empty `unresolved` is still a clarify case.
- `alternatives` keeps the top-k parses instead of collapsing to one, so the cortex
  holds a distribution over parses and can (a) prefer the parse whose slots resolve
  against the store, (b) ask, or (c) answer the union when every alternative agrees.

**`ask_clarify` is first-class.** It is reachable from every state where confidence is
below the measured threshold, or any slot is unresolved and does not resolve against the
store. It is not a fallback for "unknown thing"; it is an operator with its own score
term (the information gain of the answer) and it can win the search.

**Post-check on interpretation.** The cortex re-derives the frame deterministically from
the raw text with its own parser and compares the two on the slots that matter for the
chosen move. On disagreement it does not proceed: it asks. This is where the existing
rule-based agent earns its place - it becomes the verifier, not the whole brain - and it
is what stops the LM from silently rewriting what the user said.

The failure this protects against is the one that matters: wrong interpretation, then a
confident wrong answer reasoned from wrong state. The check converts that failure into a
question.

## 9. How the two parts talk

1. Cortex picks a move and emits a structured object:
   `{"move": "answer_from_fact", "subject": "a crow", "facts": [...], "evidence_ids": [...], "tone": "plain"}`.
2. The language module gets (move, evidence sentences, last two turns) and produces one
   or two sentences.
3. A post-check rejects any reply whose numbers or names do not appear in the evidence
   list, and falls back to the cortex's own template. The LM can be fluent and wrong;
   the check is what makes it safe.
4. Inbound, the same two-step runs in reverse: the LM turns the user's line into the
   frame in section 8, the cortex validates the slots against the store and the
   rule-based parser before any move is chosen or anything is stored.
5. Both directions keep a trace line: the frame the LM produced, the frame the
   deterministic parser produced, and where they disagreed. A disagreement is a
   question to the user, never a quiet choice.

Latency budget: 1-2 sentences at 20-30 tok/s on this laptop is 1-3 s, which is
acceptable for chat and not acceptable for a shell prompt, so the cortex keeps template
answers for the commands it owns.

## 10. Where the taught-fact memory fits

Unchanged, and now more important: the fact store is the only source of truth. The LM
is a renderer and a parser in front of it. Claims/readings keep their provenance and the
approve gate; nothing the LM generates can become a fact without the same gate.

## 11. The first runnable slice, in order

**Step 1 - language module.** Start from a pretrained small model (SmolLM2-360M-Instruct
is the best fit at 0.22 GB Q4; Qwen2.5-0.5B if we want its arithmetic) and fine-tune it
on Kaggle T4x2 on a move->text dataset generated from the agent's own dialogues (a few
thousand examples), LoRA. Measure: (a) does it render the move it was given, (b) does it
stay inside the evidence, (c) tokens/s at Q4 on CPU, (d) on the interpretation side, how
often the frame's intent and slots match a labelled set, per language.

**The baseline is the agent we already have.** Every eval is scored against the current
rule-based parser plus templates on the same items. The LM is adopted only where it beats
that baseline on fidelity or containment, or covers lines the baseline cannot parse at
all. "It feels better" is not a result; if the rule-based path wins, that is the answer
and we keep it for those moves.

Why not train from scratch: SmolLM2-135M was trained on 2T tokens. A free Kaggle session
is ~9-12 h of T4, which at this scale is on the order of 1-2B tokens at best, i.e. about
0.05-0.1% of that budget. Training from scratch at this size does not reach the numbers
in section 3; adapting a pretrained model does. That is a real correction to "train it
ourselves", and it is better said now than after a month of training.

**Step 2 - cortex driving it.** Implement the planner in .holy (tens of operators, no
matmuls), wire the LM as the renderer, and prove the split on the 60-line dialogue
battery: every reply must be a legal move and evidence-backed, with the trace showing
the chosen operator and its score.

## 12. Open items that need a measurement, not an opinion

1. Free RAM on his laptop at idle, and after loading the model (one measurement on the
   HP, not an estimate from my box).
2. Calibration of the interpretation confidence (expected calibration error per
   language) and the threshold that routes to ask_clarify. Until that is measured the
   threshold is a guess and so is every "I understood you".
3. MTP draft acceptance on our own data, before shipping the draft path.
4. Whether ggml itself links through holyshit's C FFI on the target (Arch x86-64 first).
   The plain-C call is proven (section 6); ggml adds its own build, threading and buffer
   ownership, so it still needs one test before training spend.

## 13. CPU probe: is the move-to-sentence mapping learnable from this data?

Measured 2026-12-12 on one CPU core, because no GPU was available (the Kaggle kernel
sat queued, and the free Lightning tier has no GPU). Script: `agent/langmod/train_tiny.py`.
Data: the 6,000 pairs from `agent/langmod/gen_move_data.py`, split 5,400 train / 600 held out.

Model: 547,584-parameter char-level transformer trained from scratch (D=128, 3 layers,
FFN 384, context 192, batch 16, AdamW with OneCycle), 3,400 steps = 10 epochs.

Train loss (25-step mean): 1.77 at step 200, 0.67 at 400, 0.29 at 600, 0.20 at 800,
0.11 at 1000, 0.051 at 1400, 0.024 at 1800, 0.011 at 2200, 0.0079 at 2400, 0.0060 at 3400.

Held out, 150 pairs, with the rule/template baseline scored on the same pairs:

| | follow the move | stay inside the evidence |
| --- | --- | --- |
| tiny LM (0.55M, 10 epochs) | 0.380 (57/150) | 0.244 (37/150) |
| rule baseline | 0.340 (51/150) | 0.264 (40/150) |

Per-checkpoint on 40 pairs (baseline 0.250 / 0.212 on that sample): 0.125 / 0.092 at 680
steps, 0.200 / 0.177 at 1360, 0.225 / 0.199 at 2040, 0.300 / 0.220 at 2720, 0.300 / 0.199
at 3400.

What this establishes:

1. The mapping is learnable at this size. Intent-following climbs from 0.125 at two epochs
   to 0.38 at ten, and rendering becomes exact on held-out examples: the model produces
   "Fixed: a violin is an animal, not a bird." verbatim.
2. It does not beat the deterministic template. Three examples of 150 on following the move
   (standard error on that difference is about 0.05), three fewer on containment. Level,
   not better.
3. Containment never improved with training. It sat at or just below the baseline at every
   checkpoint (0.092 to 0.244 against 0.212 to 0.264). The language model cannot be the
   guarantee that a reply stays inside the evidence; the post-check has to be the
   deterministic side, which is what section 9 already requires.
4. Train loss 0.006 against 0.38 held out is memorization. More epochs on 5,400 pairs will
   not move the held-out number; the limits are data and capacity, not steps.

What it does not establish: nothing here transfers to 135M or 360M. It tests whether the
task is learnable at all and whether a small LM out-contains a rule, not how a pretrained
360M behaves on the same data.

How to run it: `agent/langmod/kaggle/README.md`, one command (`bash agent/langmod/kaggle/push.sh`).
The CPU-side data pipeline for that run was measured at 3.4 s for both epochs, so the
GPU step is the only bottleneck and nothing needs caching.
