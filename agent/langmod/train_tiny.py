"""Tiny char-level transformer trained from scratch on the move data, on CPU.

The question this answers (main, 12-12): is the move->sentence mapping learnable
from these 6,000 pairs at all, and does the model stay inside the evidence?
It is NOT a quality claim and NOT a substitute for the 360M run: a ~0.2M
parameter model can show that the format is learnable and that the evaluation
harness works. It cannot show that a small LM will speak well.

Everything is logged to stdout, flushed, so it can run detached and be polled.

Run it (one CPU core is enough; DATA defaults to /tmp/kds/move_both.jsonl):

  DATA=/path/move_both.jsonl CKPT=/tmp/tiny.ckpt TIME_LIMIT=100 MAX_STEPS=3400 \
    EPOCHS=11 D=128 LAYERS=3 FFN=384 EVAL_EVERY=680 EVAL_N=150 \
    python3 agent/langmod/train_tiny.py

CKPT resumes from the last eval, and TIME_LIMIT exits cleanly so one run can be
chunked across short sessions on a single core. Measured results are recorded in
agent/DESIGN-LANG-CORTEX.md section 13.
"""
import json
import math
import os
import random
import re
import sys
import time

import torch
import torch.nn as nn
import torch.nn.functional as F

DATA = os.environ.get("DATA", "/tmp/kds/move_both.jsonl")
SEED = int(os.environ.get("SEED", "20261212"))
CTX = int(os.environ.get("CTX", "192"))
D = int(os.environ.get("D", "96"))
LAYERS = int(os.environ.get("LAYERS", "2"))
HEADS = int(os.environ.get("HEADS", "4"))
FFN = int(os.environ.get("FFN", "256"))
BATCH = int(os.environ.get("BATCH", "16"))
LR = float(os.environ.get("LR", "3e-3"))
MAX_STEPS = int(os.environ.get("MAX_STEPS", "900"))
EVAL_EVERY = int(os.environ.get("EVAL_EVERY", "150"))
TIME_LIMIT = float(os.environ.get("TIME_LIMIT", "0"))
EVAL_N = int(os.environ.get("EVAL_N", "40"))
MAX_NEW = int(os.environ.get("MAX_NEW", "48"))


def log(*a):
    print(*a, flush=True)


def build_example(row):
    """One training string: a compact prompt, then the reply."""
    job = row["meta"]["job"]
    lang = row["meta"]["lang"]
    user = row["messages"][1]["content"]
    gold = row["messages"][2]["content"]
    if job == "render":
        move = row["meta"]["move"]
        ev = " | ".join(l.split(": ", 1)[1] for l in user.split("\n") if l.startswith("ev-"))
        prompt = "M%s L%s E%s >" % (move, lang, ev)
    else:
        prompt = "I%s >" % user
    return prompt, gold


def main():
    torch.manual_seed(SEED)
    random.seed(SEED)
    torch.set_num_threads(max(1, os.cpu_count() or 1))
    rows = [json.loads(l) for l in open(DATA, encoding="utf-8")]
    pairs = [build_example(r) for r in rows]

    # deterministic split by class so held-out items are same-shape but unseen
    idx = list(range(len(pairs)))
    random.shuffle(idx)
    cut = int(len(idx) * 0.9)
    tr = [pairs[i] for i in idx[:cut]]
    ev = [pairs[i] for i in idx[cut:]]

    chars = sorted({c for p, g in pairs for c in p + g})
    chars = ["<pad>"] + chars + ["\x03"]
    stoi = {c: i for i, c in enumerate(chars)}
    V = len(chars)
    log("vocab", V, "train", len(tr), "eval", len(ev))

    def enc(prompt, gold=None):
        ids = [stoi[c] for c in prompt if c in stoi]
        if gold is None:
            return ids
        tgt = [stoi[c] for c in gold if c in stoi] + [stoi["\x03"]]
        return ids + tgt, len(ids)

    def batchify(items):
        X, Y = [], []
        for prompt, gold in items:
            ids, plen = enc(prompt, gold)
            ids = ids[:CTX]
            plen = min(plen, len(ids))
            x = ids[:-1]
            y = ids[1:]
            # mask the prompt part: only the reply contributes to the loss
            y = [(-100 if i < plen - 1 else t) for i, t in enumerate(y)]
            X.append(x)
            Y.append(y)
        n = max(len(x) for x in X)
        pad = stoi["<pad>"]
        X = [x + [pad] * (n - len(x)) for x in X]
        Y = [y + [-100] * (n - len(y)) for y in Y]
        return torch.tensor(X), torch.tensor(Y)

    class Block(nn.Module):
        def __init__(self):
            super().__init__()
            self.ln1 = nn.LayerNorm(D)
            self.att = nn.MultiheadAttention(D, HEADS, batch_first=True)
            self.ln2 = nn.LayerNorm(D)
            self.ff = nn.Sequential(nn.Linear(D, FFN), nn.GELU(), nn.Linear(FFN, D))

        def forward(self, x):
            h = self.ln1(x)
            mask = torch.triu(torch.full((x.size(1), x.size(1)), float("-inf")), 1)
            a, _ = self.att(h, h, h, attn_mask=mask, need_weights=False)
            x = x + a
            return x + self.ff(self.ln2(x))

    class Tiny(nn.Module):
        def __init__(self):
            super().__init__()
            self.emb = nn.Embedding(V, D)
            self.pos = nn.Embedding(CTX, D)
            self.blocks = nn.ModuleList([Block() for _ in range(LAYERS)])
            self.ln = nn.LayerNorm(D)
            self.head = nn.Linear(D, V, bias=False)

        def forward(self, x):
            p = torch.arange(x.size(1))[None, :]
            h = self.emb(x) + self.pos(p)
            for b in self.blocks:
                h = b(h)
            return self.head(self.ln(h))

    model = Tiny()
    nparam = sum(p.numel() for p in model.parameters())
    log("params", nparam)
    opt = torch.optim.AdamW(model.parameters(), lr=LR)
    steps_per_epoch = max(1, len(tr) // BATCH)
    EPOCHS = int(os.environ.get("EPOCHS", "2"))
    total = min(MAX_STEPS, steps_per_epoch * EPOCHS)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=LR, total_steps=total)
    CKPT = os.environ.get("CKPT", "")
    start_step = 0
    if CKPT and os.path.exists(CKPT):
        ck = torch.load(CKPT, map_location="cpu")
        model.load_state_dict(ck["model"]); opt.load_state_dict(ck["opt"]); sched.load_state_dict(ck["sched"])
        start_step = int(ck["step"])
        log("resumed from checkpoint at step %d" % start_step)

    # ---------------------------------------------------------------- baseline
    def baseline_render(prompt):
        ev = prompt.split(" E", 1)[1].split(" >")[0] if " E" in prompt else ""
        if prompt.startswith("Mrefuse_unknown"):
            return "i do not know"
        if prompt.startswith("Mask_clarify"):
            return "which one did you mean"
        return ev.split(" | ")[0] if ev else "i do not know"

    def baseline_interpret(prompt):
        line = prompt[2:-2] if prompt.startswith("I") else prompt
        if re.match(r"^(remember|จำ)", line):
            intent = "teach"
        elif re.search(r"(ไหม|หรือไม่|\?)\s*$", line) or line.startswith(("is ", "are ", "does ", "do ")):
            intent = "ask_is_a"
        elif line.startswith(("no,", "actually", "ขอแก้ไข", "ไม่ใช่")):
            intent = "correct"
        elif re.search(r"(อะไร|what)", line):
            intent = "ask_is_a"
        else:
            intent = "unparsed"
        return json.dumps({"intent": intent})

    # ---------------------------------------------------------------- scoring
    WORD = re.compile(r"[A-Za-zก-๙]+")

    def score(prompt, reply, gold):
        rep = set(WORD.findall(reply))
        ev_words = set(WORD.findall(prompt))
        contain = (len(rep & ev_words) / len(rep)) if rep else 0.0
        if prompt.startswith("I"):
            m = re.search(r"\{.*\}", reply)
            try:
                got = json.loads(m.group(0))["intent"] if m else ""
            except Exception:
                got = ""
            want = ""
            try:
                want = json.loads(gold)["intent"]
            except Exception:
                pass
            return {"follow": 1.0 if got == want else 0.0, "contain": contain}
        if prompt.startswith("Mrefuse_unknown"):
            follow = 1.0 if re.search(r"(not (know|taught)|do not know|ไม่รู้|ไม่เคย)", reply) else 0.0
        elif prompt.startswith("Mask_clarify"):
            follow = 1.0 if ("?" in reply or "หรือ" in reply or " or " in reply) else 0.0
        else:
            need = list(set(WORD.findall(gold)))[:3]
            follow = 1.0 if all(w in rep for w in need) else 0.0
        return {"follow": follow, "contain": contain}

    def evaluate():
        model.eval()
        got_m, base_m = [], []
        with torch.no_grad():
            for prompt, gold in ev[:EVAL_N]:
                ids = enc(prompt)[: CTX - MAX_NEW]
                x = torch.tensor([ids])
                out = []
                for _ in range(MAX_NEW):
                    logits = model(x[:, -CTX:])[:, -1, :]
                    nxt = int(torch.argmax(logits, dim=-1))
                    if chars[nxt] == "\x03":
                        break
                    out.append(chars[nxt])
                    x = torch.cat([x, torch.tensor([[nxt]])], dim=1)
                reply = "".join(out)
                if prompt.startswith("I"):
                    b = baseline_interpret(prompt)
                else:
                    b = baseline_render(prompt)
                got_m.append(score(prompt, reply, gold))
                base_m.append(score(prompt, b, gold))
        model.train()
        def avg(ms, k):
            return sum(m[k] for m in ms) / max(1, len(ms))
        return (avg(got_m, "follow"), avg(got_m, "contain"),
                avg(base_m, "follow"), avg(base_m, "contain"))

    model.train()
    t0 = time.time()
    losses = []
    step = start_step
    while step < total:
        random.shuffle(tr)
        for i in range(0, len(tr) - BATCH, BATCH):
            X, Y = batchify(tr[i:i + BATCH])
            logits = model(X)
            loss = F.cross_entropy(logits.reshape(-1, V), Y.reshape(-1), ignore_index=-100)
            opt.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            try:
                sched.step()
            except Exception:
                pass
            losses.append(float(loss))
            step += 1
            if TIME_LIMIT and (time.time() - t0) > TIME_LIMIT:
                if CKPT:
                    torch.save({"step": step, "model": model.state_dict(), "opt": opt.state_dict(),
                                "sched": sched.state_dict()}, CKPT)
                log("TIME_BUDGET_HIT step %d" % step)
                return
            if step % 25 == 0:
                log("step %d loss %.4f lr %.2e %.1fs" % (step, sum(losses[-25:]) / len(losses[-25:]),
                                                         sched.get_last_lr()[0], time.time() - t0))
            if step % EVAL_EVERY == 0 or step == total:
                f, c, bf, bc = evaluate()
                log("EVAL step %d model_follow %.3f model_contain %.3f base_follow %.3f base_contain %.3f"
                    % (step, f, c, bf, bc))
                if CKPT:
                    torch.save({"step": step, "model": model.state_dict(), "opt": opt.state_dict(),
                                "sched": sched.state_dict()}, CKPT)
            if step >= total:
                break
    # a couple of real generations for the report
    model.eval()
    with torch.no_grad():
        for prompt, gold in ev[:4]:
            ids = enc(prompt)[: CTX - MAX_NEW]
            x = torch.tensor([ids])
            out = []
            for _ in range(MAX_NEW):
                logits = model(x[:, -CTX:])[:, -1, :]
                nxt = int(torch.argmax(logits, dim=-1))
                if chars[nxt] == "\x03":
                    break
                out.append(chars[nxt])
                x = torch.cat([x, torch.tensor([[nxt]])], dim=1)
            log("SAMPLE prompt=%r" % prompt[:90])
            log("SAMPLE gold=%r" % gold[:90])
            log("SAMPLE out =%r" % "".join(out)[:90])
    f, c, bf, bc = evaluate()
    log("FINAL model_follow %.3f model_contain %.3f base_follow %.3f base_contain %.3f"
        % (f, c, bf, bc))
    log("done in %.1f min" % ((time.time() - t0) / 60))


if __name__ == "__main__":
    main()
