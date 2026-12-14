# Running the language-module LoRA on Kaggle

One command, once a Kaggle API token exists:

```sh
bash agent/langmod/kaggle/push.sh          # push the kernel and print its status
bash agent/langmod/kaggle/push.sh status   # status only
bash agent/langmod/kaggle/push.sh output   # download the log and outputs
```

Everything else is already in place: the dataset is published, the config is pinned in
the script, and the kernel metadata names the dataset source and asks for a GPU.

## What has to exist before it runs

1. A Kaggle API token at `~/.kaggle/access_token` (kaggle.com, Settings, API, Create New
   Token). The push script reads it from there and never prints it. The installed CLI
   ignores `kaggle.json` for this and honours `KAGGLE_API_TOKEN`, which the script sets.
2. The dataset `ashnex/hs-ai-langmod-data` (4.9 MB, `move_both.jsonl` plus its generator).
   It is already published. To rebuild it from scratch:

   ```sh
   python3 agent/langmod/gen_move_data.py > /tmp/move_both.jsonl   # 6,000 pairs
   # put move_both.jsonl and dataset-metadata.json in one directory, then
   kaggle datasets version -p <that directory> -m "regenerate"
   ```

3. Nothing else. No card, no paid tier: this runs on the account's free GPU quota.

## What it runs, pinned

`hs_ai_langmod.py`, unchanged from the version that was pushed as v3:

| | |
| --- | --- |
| base model | `HuggingFaceTB/SmolLM2-360M-Instruct` |
| adapters | LoRA r=16, alpha=32, dropout 0.05, on q/k/v/o |
| epochs | 2 |
| learning rate | 2e-4 |
| max length | 384 tokens |
| eval sample | 240 held-out examples |
| seed | 20261212 |

It prints, in order: the `/kaggle/input` listing, the data file it picked, the torch and
CUDA versions, every GPU name, the trainable-parameter count, a loss line every 50 steps,
then the eval table with the rule baseline on the same examples, a few real generations,
and the total training time.

## Why the data pipeline is not the bottleneck

Measured on the one-core box, on the real data and the real tokenizer, running the exact
code path the kernel uses (chat template twice plus tokenization twice per example, then
collate):

| step | time |
| --- | --- |
| parse 6,240 rows and stratified split | 0.04 s |
| load tokenizer | 4.6 s (one-off, includes the download) |
| per example (2x chat template + 2x tokenize) | 0.33 ms |
| full pipeline for both epochs (10,568 examples) | 3.4 s |

Sequence lengths: mean 193 tokens, max 371, so the 384 cap truncates nothing.

Against a T4 run of roughly 25 to 40 minutes, 3.4 seconds of CPU work cannot dominate,
so there is nothing to cache or precompute. The only slow part is the GPU step itself.

## Where the numbers go

The eval output belongs in section 13 of `agent/DESIGN-LANG-CORTEX.md`, beside the CPU
probe and with the rule baseline in the same table. A GPU run is the one thing the CPU
probe could not settle: whether a pretrained 360M model beats the rule baseline on
containment, which the 0.55M CPU model did not.

## Quota

The account's state is visible from the API without a browser:

```sh
curl -s -H "Authorization: Bearer $(cat ~/.kaggle/access_token)" \
  https://www.kaggle.com/api/v1/kernels/quota
```

On 14 Dec 2026 it reported 49 s of GPU used out of 108,000 s (30 h), nothing reserved,
refreshing on 19 Dec. A kernel sitting in QUEUED with that state is a scheduler queue,
not a spent quota and not an account block.
