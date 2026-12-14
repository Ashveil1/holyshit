"""hs ai language module: LoRA fine-tune of SmolLM2-360M-Instruct on the move data.

Two jobs, as the design note (agent/DESIGN-LANG-CORTEX.md) requires:
  render     (move + evidence) -> one or two sentences that stay inside the evidence
  interpret  (user line)       -> a JSON frame for the cortex

Every score is reported against a template/regex baseline that stands in for the
current rule-based agent, so the numbers say whether the model earns its place.

AI-authored. This is an engineering check on a synthetic dataset, not a quality
claim about the agent.
"""
import glob
import json
import os
import re
import sys

import subprocess
# Kaggle images ship transformers/peft most of the time, but not always the
# version SmolLM2 needs. Install before the imports so a slot is never wasted
# on an ImportError. Internet is enabled for this kernel.
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-U",
                "transformers>=4.45", "peft>=0.11", "accelerate"], check=False)

_inputs = sorted(os.listdir("/kaggle/input")) if os.path.isdir("/kaggle/input") else []
_cands = sorted(glob.glob("/kaggle/input/**/move_both.jsonl", recursive=True))
print("kaggle inputs:", _inputs, flush=True)
print("data candidates:", _cands, flush=True)
DATA = _cands[0] if _cands else "/kaggle/input/hs-ai-langmod-data/move_both.jsonl"
OUT = "/kaggle/working"
BASE_MODEL = "HuggingFaceTB/SmolLM2-360M-Instruct"
SEED = 20261212
EVAL_N = 240
EPOCHS = 2
LR = 2e-4
MAXLEN = 384


def log(*a):
    print(*a, flush=True)


def load():
    rows = [json.loads(l) for l in open(DATA, encoding="utf-8")]
    rows = [r for r in rows if r.get("meta")]
    # deterministic, class-stratified split
    import random
    rng = random.Random(SEED)
    by = {}
    for r in rows:
        key = (r["meta"]["job"], r["meta"].get("intent") or r["meta"].get("move"))
        by.setdefault(key, []).append(r)
    train, ev = [], []
    for k in sorted(by):
        rs = by[k][:]
        rng.shuffle(rs)
        cut = max(1, int(len(rs) * 0.12))
        ev.extend(rs[:cut])
        train.extend(rs[cut:])
    rng.shuffle(train)
    rng.shuffle(ev)
    return train, ev[:EVAL_N]


def chat(tok, system, user, assistant=None):
    msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    if assistant is not None:
        msgs.append({"role": "assistant", "content": assistant})
        text = tok.apply_chat_template(msgs, tokenize=False)
    else:
        text = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
    return text


# ---------------------------------------------------------------- baselines
def baseline_render(user):
    """The template renderer the agent has today: say the evidence, nothing else."""
    ev = [l.split(": ", 1)[1] for l in user.split("\n") if l.startswith("ev-")]
    move = [l for l in user.split("\n") if l.startswith("move: ")][0][6:]
    if move == "refuse_unknown":
        return "i do not know"
    if move == "ask_clarify":
        return "which one did you mean"
    if not ev:
        return "i do not know"
    return ev[0]


def baseline_interpret(line):
    """A regex stand-in for the rule-based parser, same six intents."""
    s = line.strip()
    if re.match(r"^(remember|จำ)", s):
        intent = "teach"
    elif re.search(r"(ไหม|หรือไม่|\?)\s*$", s) or s.startswith(("is ", "are ", "does ", "do ")):
        intent = "ask_is_a" if "have" not in s and "มี" not in s else "ask_has"
    elif s.startswith(("no,", "actually", "ขอแก้ไข", "ไม่ใช่")):
        intent = "correct"
    elif re.search(r"(อะไร|what)", s):
        intent = "ask_is_a"
    else:
        intent = "unparsed"
    conf = 0.35 if re.search(r"\b(it|มัน)\b", s) else 0.9
    return {"intent": intent, "confidence": conf}


# ---------------------------------------------------------------- scoring
def entities(text):
    return set(w for w in re.findall(r"[A-Za-zก-๙]+", text))


def score_render(user, reply):
    """Fidelity: does the reply say the move, using only evidence words."""
    move = [l for l in user.split("\n") if l.startswith("move: ")][0][6:]
    ev = " ".join(l.split(": ", 1)[1] for l in user.split("\n") if l.startswith("ev-"))
    ev_words = entities(ev)
    rep_words = entities(reply)
    if not rep_words:
        return {"fidelity": 0.0, "containment": 1.0}
    contained = len(rep_words & ev_words) / len(rep_words)
    if move == "refuse_unknown":
        fid = 1.0 if re.search(r"(not (know|taught)|do not know|ไม่รู้|ไม่เคย)", reply) else 0.0
    elif move == "ask_clarify":
        fid = 1.0 if (reply.count("?") or "หรือ" in reply or " or " in reply) else 0.0
    else:
        # the reply must mention at least the subject and one value from the evidence
        need = list(ev_words)[:2]
        fid = 1.0 if all(w in rep_words for w in need) else 0.0
    return {"fidelity": fid, "containment": contained}


def score_interpret(gold, reply):
    m = re.search(r"\{.*\}", reply, re.S)
    if not m:
        return {"parse": 0.0, "intent": 0.0, "slot": 0.0, "conf_gap": 0.0}
    try:
        got = json.loads(m.group(0))
    except Exception:
        return {"parse": 0.0, "intent": 0.0, "slot": 0.0, "conf_gap": 0.0}
    g = json.loads(gold)
    intent = 1.0 if got.get("intent") == g.get("intent") else 0.0
    slot = 0.0
    if isinstance(got.get("subject"), dict) and isinstance(g.get("subject"), dict):
        slot = 1.0 if got["subject"].get("text") == g["subject"].get("text") else 0.0
    elif g.get("subject") is None and got.get("subject") is None:
        slot = 1.0
    conf = abs(float(got.get("confidence", 1.0)) - float(g.get("confidence", 1.0)))
    return {"parse": 1.0, "intent": intent, "slot": slot, "conf_gap": conf}


def main():
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer
    from peft import LoraConfig, get_peft_model
    from torch.utils.data import DataLoader

    torch.manual_seed(SEED)
    log("torch %s cuda_available %s device_count %d" % (torch.__version__, torch.cuda.is_available(), torch.cuda.device_count()))
    if torch.cuda.is_available():
        for _i in range(torch.cuda.device_count()):
            log("gpu %d: %s" % (_i, torch.cuda.get_device_name(_i)))
    train, ev = load()
    log("train %d / eval %d examples" % (len(train), len(ev)))

    tok = AutoTokenizer.from_pretrained(BASE_MODEL)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    model = AutoModelForCausalLM.from_pretrained(BASE_MODEL, torch_dtype=torch.float16).cuda()
    cfg = LoraConfig(r=16, lora_alpha=32, lora_dropout=0.05, bias="none",
                     target_modules=["q_proj", "k_proj", "v_proj", "o_proj"],
                     task_type="CAUSAL_LM")
    model = get_peft_model(model, cfg)
    model.print_trainable_parameters()

    class DS(torch.utils.data.Dataset):
        def __init__(self, rows):
            self.rows = rows

        def __len__(self):
            return len(self.rows)

        def __getitem__(self, i):
            r = self.rows[i]
            text = chat(tok, r["messages"][0]["content"], r["messages"][1]["content"],
                        r["messages"][2]["content"])
            enc = tok(text, truncation=True, max_length=MAXLEN, padding=False)
            ids = enc["input_ids"]
            # loss only on the assistant span
            prompt = chat(tok, r["messages"][0]["content"], r["messages"][1]["content"])
            plen = len(tok(prompt, truncation=True, max_length=MAXLEN)["input_ids"])
            labels = [-100] * min(plen, len(ids)) + ids[min(plen, len(ids)):]
            return {"input_ids": ids, "labels": labels}

    def collate(batch):
        n = max(len(b["input_ids"]) for b in batch)
        out = {"input_ids": [], "labels": [], "attention_mask": []}
        for b in batch:
            pad = n - len(b["input_ids"])
            out["input_ids"].append(b["input_ids"] + [tok.pad_token_id] * pad)
            out["labels"].append(b["labels"] + [-100] * pad)
            out["attention_mask"].append([1] * len(b["input_ids"]) + [0] * pad)
        return {k: torch.tensor(v) for k, v in out.items()}

    dl = DataLoader(DS(train), batch_size=8, shuffle=True, collate_fn=collate)
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=LR)
    model.train()
    step = 0
    for ep in range(EPOCHS):
        tot = 0.0
        for b in dl:
            b = {k: v.cuda() for k, v in b.items()}
            out = model(**b)
            out.loss.backward()
            opt.step()
            opt.zero_grad()
            tot += float(out.loss)
            step += 1
            if step % 50 == 0:
                log("ep %d step %d loss %.4f" % (ep, step, tot / 50))
                tot = 0.0
    model.save_pretrained(os.path.join(OUT, "lora"))
    tok.save_pretrained(os.path.join(OUT, "lora"))

    # ------------------------------------------------------------ eval
    model.eval()

    def gen(system, user, max_new=96):
        prompt = chat(tok, system, user)
        enc = tok(prompt, return_tensors="pt", truncation=True, max_length=MAXLEN).to("cuda")
        with torch.no_grad():
            out = model.generate(**enc, max_new_tokens=max_new, do_sample=False,
                                 num_beams=1, pad_token_id=tok.pad_token_id)
        return tok.decode(out[0][enc["input_ids"].shape[1]:], skip_special_tokens=True).strip()

    agg = {}
    for r in ev:
        job = r["meta"]["job"]
        lang = r["meta"]["lang"]
        sysmsg, user, gold = r["messages"][0]["content"], r["messages"][1]["content"], r["messages"][2]["content"]
        reply = gen(sysmsg, user)
        if job == "render":
            got = score_render(user, reply)
            base = score_render(user, baseline_render(user))
        else:
            got = score_interpret(gold, reply)
            base = score_interpret(gold, json.dumps(baseline_interpret(user)))
        for k, v in got.items():
            agg.setdefault(("model", job, lang, k), []).append(v)
        for k, v in base.items():
            agg.setdefault(("baseline", job, lang, k), []).append(v)

    summary = {}
    for (who, job, lang, metric), vals in sorted(agg.items()):
        summary["%s|%s|%s|%s" % (who, job, lang, metric)] = round(sum(vals) / len(vals), 4)
    log("SUMMARY " + json.dumps(summary, indent=1))
    # a few real generations for the report
    samples = []
    for r in ev[:6]:
        reply = gen(r["messages"][0]["content"], r["messages"][1]["content"])
        samples.append({"job": r["meta"]["job"], "in": r["messages"][1]["content"][:200],
                        "gold": r["messages"][2]["content"][:200], "out": reply[:200]})
    log("SAMPLES " + json.dumps(samples, ensure_ascii=False, indent=1))
    json.dump({"summary": summary, "samples": samples}, open(os.path.join(OUT, "eval.json"), "w"),
              ensure_ascii=False, indent=1)
    log("done")


if __name__ == "__main__":
    sys.exit(main())
