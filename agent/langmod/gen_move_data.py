#!/usr/bin/env python3
"""gen_move_data.py - build the (move, evidence) -> text training set for the
hs ai language module.

The language module in this design is a renderer: the cortex decides the move,
the module says it. So every training example is a move object plus the
evidence lines the cortex allows, and the target is one or two natural
sentences in the requested language that say only what the evidence says.

Output: JSONL, one object per line:
  {"messages": [{"role": "system", ...}, {"role": "user", ...},
                {"role": "assistant", ...}],
   "meta": {"move": ..., "lang": ..., "evidence_ids": [...]}}

AI-generated data. The phrasings are templates with surface variation, so what
this trains is the move->sentence mapping and the habit of staying inside the
evidence, not world knowledge. Facts are deliberately trivial and invented so
the model cannot answer from pretraining.
"""
import argparse
import json
import random

SYSTEM_RENDER = (
    "You are the language module of a small local agent. You never decide what "
    "to say: you are given a move and the evidence the agent allows, and you say "
    "it in one or two short sentences in the requested language. Use only names, "
    "numbers and facts that appear in the evidence. If the move is "
    "refuse_unknown, say plainly that you were not taught it. Never add facts."
)
SYSTEM_INTERPRET = (
    "You are the language module of a small local agent. You never decide what "
    "to do: you turn the user's line into a JSON frame for the planning part. "
    "Copy the user's words into the slots verbatim, never rename or translate "
    "them. If a word cannot be bound (a pronoun, a missing slot), put it in "
    "unresolved and lower the confidence. If two readings are plausible, keep "
    "both in alternatives. Output JSON only, no prose."
)
SYSTEM = SYSTEM_RENDER

NOUNS = [
    ("a crow", "อีกา"), ("a robin", "โรบิน"), ("an owl", "นกฮูก"),
    ("a whale", "วาฬ"), ("a shark", "ฉลาม"), ("a lion", "สิงห์"),
    ("a tiger", "เสือ"), ("a frog", "กบ"), ("a rose", "กุหลาบ"),
    ("a truck", "รถบรรทุก"), ("a phone", "โทรศัพท์"), ("a violin", "ไวโอลิน"),
    ("a robot", "หุ่นยนต์"), ("a crow", "อีกา"), ("a bee", "ผึ้ง"),
]
KINDS = [
    ("a bird", "นก"), ("a mammal", "สัตว์เลี้ยงลูกด้วยนม"), ("an animal", "สัตว์"),
    ("a machine", "เครื่องจักร"), ("an instrument", "เครื่องดนตรี"),
    ("a plant", "พืช"), ("a fish", "ปลา"), ("an insect", "แมลง"),
]
PARTS = [
    ("a wing", "ปีก"), ("a tail", "หาง"), ("a screen", "จอ"),
    ("a wheel", "ล้อ"), ("stripes", "ลาย"), ("a sting", "เหล็กใน"),
]

TH_PARTICLE = ["ครับ", "ค่ะ", ""]


def ev(i, text):
    return "ev-%d: %s" % (i, text)


def answer_from_fact(rng, lang):
    (en, th), (ken, kth), (pen, pth) = rng.choice(NOUNS), rng.choice(KINDS), rng.choice(PARTS)
    if rng.random() < 0.6:
        if lang == "en":
            facts = [(ev(1, "%s is %s" % (en, ken)), "%s is %s" % (en, ken))]
            target = rng.choice([
                "%s is %s." % (en.capitalize(), ken),
                "%s - that is %s." % (en.capitalize(), ken),
                "I was taught that %s is %s." % (en, ken),
            ])
        else:
            facts = [(ev(1, "%s เป็น %s" % (th, kth)), "%s เป็น %s" % (th, kth))]
            p = rng.choice(TH_PARTICLE)
            target = rng.choice([
                "%s เป็น %s%s" % (th, kth, p),
                "%s เป็น%s%s" % (th, kth, p),
                "ที่สอนไว้คือ %s เป็น %s%s" % (th, kth, p),
            ])
        return facts, target
    if lang == "en":
        facts = [(ev(1, "%s has %s" % (en, pen)), "%s has %s" % (en, pen))]
        target = rng.choice([
            "%s has %s." % (en.capitalize(), pen),
            "I was taught that %s has %s." % (en, pen),
        ])
    else:
        facts = [(ev(1, "%s มี %s" % (th, pth)), "%s มี %s" % (th, pth))]
        p = rng.choice(TH_PARTICLE)
        target = rng.choice([
            "%s มี %s%s" % (th, pth, p),
            "ที่สอนไว้คือ %s มี %s%s" % (th, pth, p),
        ])
    return facts, target


def ask_clarify(rng, lang):
    picks = rng.sample(NOUNS, 2)
    if lang == "en":
        facts = [(ev(i + 1, "%s is %s" % (p[0], rng.choice(KINDS)[0])), "%s is %s" % (p[0], rng.choice(KINDS)[0]))
                 for i, p in enumerate(picks)]
        names = [p[0] for p in picks]
        target = rng.choice([
            "Did you mean %s or %s?" % (names[0], names[1]),
            "Which one - %s or %s?" % (names[0], names[1]),
        ])
    else:
        facts = [(ev(i + 1, "%s เป็น %s" % (p[1], rng.choice(KINDS)[1])), "%s เป็น %s" % (p[1], rng.choice(KINDS)[1]))
                 for i, p in enumerate(picks)]
        names = [p[1] for p in picks]
        p = rng.choice(TH_PARTICLE)
        target = rng.choice([
            "หมายถึง %s หรือ %s%s?" % (names[0], names[1], p),
            "อันไหนครับ %s หรือ %s" % (names[0], names[1]) if p == "ครับ" else "อันไหน %s หรือ %s" % (names[0], names[1]),
        ])
    return facts, target


def acknowledge_teach(rng, lang):
    (en, th), (ken, kth) = rng.choice(NOUNS), rng.choice(KINDS)
    if lang == "en":
        facts = [(ev(1, "%s is %s" % (en, ken)), "%s is %s" % (en, ken))]
        target = rng.choice([
            "Remembered: %s is %s." % (en, ken),
            "Got it, %s is %s." % (en, ken),
            "Stored: %s is %s." % (en, ken),
        ])
    else:
        facts = [(ev(1, "%s เป็น %s" % (th, kth)), "%s เป็น %s" % (th, kth))]
        p = rng.choice(TH_PARTICLE)
        target = rng.choice([
            "จำไว้แล้ว%s %s เป็น %s" % (p, th, kth),
            "จำไว้แล้ว %s เป็น %s%s" % (th, kth, p),
            "เรียบร้อย %s เป็น %s%s" % (th, kth, p),
        ])
    return facts, target


def refuse_unknown(rng, lang):
    (en, th) = rng.choice(NOUNS)
    if lang == "en":
        return [(ev(1, "%s is not in the fact store" % en), "%s is not in the fact store" % en)], rng.choice([
            "I do not know %s." % en,
            "I was not taught %s." % en,
            "Not that I know - I have nothing on %s." % en,
        ])
    p = rng.choice(TH_PARTICLE)
    return [(ev(1, "ไม่มีข้อมูลของ %s" % th), "ไม่มีข้อมูลของ %s" % th)], rng.choice([
        "ไม่รู้จัก %s%s" % (th, p),
        "ยังไม่เคยถูกสอนเรื่อง %s%s" % (th, p),
    ])


def correct_fact(rng, lang):
    (en, th) = rng.choice(NOUNS)
    k1, k2 = rng.sample(KINDS, 2)
    if lang == "en":
        facts = [(ev(1, "%s is %s" % (en, k1[0])), "%s is %s" % (en, k1[0])),
                 (ev(2, "correction: %s is %s" % (en, k2[0])), "%s is %s" % (en, k2[0]))]
        return facts, "Fixed: %s is %s, not %s." % (en, k2[0], k1[0])
    facts = [(ev(1, "%s เป็น %s" % (th, k1[1])), "%s เป็น %s" % (th, k1[1])),
             (ev(2, "แก้ไข: %s เป็น %s" % (th, k2[1])), "%s เป็น %s" % (th, k2[1]))]
    p = rng.choice(TH_PARTICLE)
    return facts, "แก้ไว้แล้ว%s %s เป็น %s (ไม่ใช่ %s)" % (p, th, k2[1], k1[1])


MOVES = {
    "answer_from_fact": answer_from_fact,
    "ask_clarify": ask_clarify,
    "acknowledge_teach": acknowledge_teach,
    "refuse_unknown": refuse_unknown,
    "correct_fact": correct_fact,
}


def interpret(rng, lang):
    """(user line, frame dict). The line is generated from the intent, so the
    label is correct by construction rather than by a parser we are imitating."""
    (en, th) = rng.choice(NOUNS)
    (ken, kth) = rng.choice(KINDS)
    (pen, pth) = rng.choice(PARTS)
    r = rng.random()
    if r < 0.28:                       # teach
        if lang == "en":
            line = rng.choice(["remember %s is %s" % (en, ken), "%s is %s" % (en, ken)])
        else:
            line = rng.choice(["จำไว้ว่า %s เป็น %s" % (th, kth), "%s เป็น %s" % (th, kth)])
        frame = {"intent": "teach", "relation": "is-a", "polarity": "pos"}
    elif r < 0.50:                     # yes/no question about a kind
        if lang == "en":
            line = rng.choice(["is %s %s" % (en, ken), "are %s %s" % (en, ken)])
        else:
            line = rng.choice(["%s เป็น %s ไหม" % (th, kth), "%s เป็น%sไหม" % (th, kth)])
        frame = {"intent": "ask_is_a", "relation": "is-a", "polarity": "pos"}
    elif r < 0.68:                     # recall question
        if lang == "en":
            line = rng.choice(["what is %s" % en, "tell me about %s" % en])
        else:
            line = rng.choice(["%s คือ อะไร" % th, "%s คืออะไร" % th])
        frame = {"intent": "ask_is_a", "relation": "none", "polarity": "pos"}
    elif r < 0.80:                     # has question: open ("what does X have")
        if lang == "en":               # has no object slot, closed does
            line = rng.choice(["does %s have %s" % (en, pen), "what does %s have" % en])
        else:
            line = rng.choice(["%s มี อะไร" % th, "%s มี%sไหม" % (th, pth)])
        frame = {"intent": "ask_has", "relation": "has", "polarity": "pos"}
        if "อะไร" in line or "what" in line.lower():
            frame["open"] = True
    elif r < 0.90:                     # correction
        if lang == "en":
            line = rng.choice(["no, %s is %s" % (en, ken), "actually %s is %s" % (en, ken)])
        else:
            line = rng.choice(["ขอแก้ไข: %s เป็น %s" % (th, kth), "ไม่ใช่ %s เป็น %s" % (th, kth)])
        frame = {"intent": "correct", "relation": "is-a", "polarity": "pos"}
    else:                              # ambiguous: a pronoun with no referent
        if lang == "en":
            line = rng.choice(["what is it", "where is it", "what does it have"])
        else:
            line = rng.choice(["มัน คือ อะไร", "มัน อยู่ที่ไหน", "มัน มี อะไร"])
        frame = {"intent": "ask_is_a" if ("อะไร" in line or "what" in line) else "ask_where",
                 "relation": "none", "polarity": "pos",
                 "confidence": 0.35,
                 "unresolved": ["มัน" if lang == "th" else "it"],
                 "alternatives": [{"intent": "ask_is_a", "confidence": 0.35},
                                  {"intent": "ask_has", "confidence": 0.3}]}
    out = {"intent": frame["intent"], "relation": frame["relation"],
           "polarity": frame["polarity"]}
    # a pronoun line has no bound subject: it stays in unresolved, never a guess
    if "unresolved" not in frame:
        out["subject"] = {"text": th if lang == "th" else en, "lang": lang}
    # a recall question ("what is X") has no object slot; only yes/no and
    # teach/correct carry one, and it is in the line's own language
    if (frame["relation"] != "none" and not frame.get("open")
            and frame["intent"] in ("teach", "correct", "ask_is_a", "ask_has")):
        if frame["relation"] == "is-a":
            obj = kth if lang == "th" else ken
        else:
            obj = pth if lang == "th" else pen
        out["object"] = {"text": obj, "lang": lang}
    out["confidence"] = frame.get("confidence", 0.95)
    out["unresolved"] = frame.get("unresolved", [])
    out["alternatives"] = frame.get("alternatives", [])
    return line, out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="move_render.jsonl")
    ap.add_argument("--n", type=int, default=6000)
    ap.add_argument("--seed", type=int, default=20261212)
    ap.add_argument("--kind", choices=["render", "interpret", "both"], default="render")
    args = ap.parse_args()
    rng = random.Random(args.seed)
    counts = {}
    with open(args.out, "w", encoding="utf-8") as f:
        for _ in range(args.n):
            if args.kind != "render" and (args.kind == "interpret" or rng.random() < 0.5):
                lang = "th" if rng.random() < 0.5 else "en"
                line, frame = interpret(rng, lang)
                row = {
                    "messages": [
                        {"role": "system", "content": SYSTEM_INTERPRET},
                        {"role": "user", "content": line},
                        {"role": "assistant", "content": json.dumps(frame, ensure_ascii=False)},
                    ],
                    "meta": {"job": "interpret", "lang": lang, "intent": frame["intent"]},
                }
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
                key = "interpret:" + frame["intent"]
                counts[key] = counts.get(key, 0) + 1
                continue
            move = rng.choice(list(MOVES))
            lang = "th" if rng.random() < 0.5 else "en"
            facts, target = MOVES[move](rng, lang)
            evid = "\n".join(t for t, _ in facts)
            user = ("move: %s\nlang: %s\nevidence:\n%s\n" % (move, lang, evid))
            row = {
                "messages": [
                    {"role": "system", "content": SYSTEM_RENDER},
                    {"role": "user", "content": user},
                    {"role": "assistant", "content": target},
                ],
                "meta": {"job": "render", "move": move, "lang": lang,
                         "evidence_ids": [t.split(":")[0] for t, _ in facts]},
            }
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            counts[move] = counts.get(move, 0) + 1
    print("wrote %d examples to %s" % (args.n, args.out))
    for k in sorted(counts):
        print("  %-18s %d" % (k, counts[k]))


if __name__ == "__main__":
    main()
