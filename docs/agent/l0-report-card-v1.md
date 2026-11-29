# L0 report card v1

Label: AI-authored / not human-validated. Baseline before any L1 work; three separate tracks, never one blended score.
Binary: fd37f5a89e6aa38a

## 1. Mechanics (sentence to triple, triple + polarity)

| set | P | R | F1 | false-extraction fixtures |
|---|---|---|---|---|
| reader_eval.txt (IN-SAMPLE, patterns were built on it) | 1.0 | 0.0 | 0.0 | 0 |
| mechanics-heldout-v1 (HELD-OUT) | 1.0 | 0.0 | 0.0 | 0 |
| &nbsp;&nbsp;heldout-v1 en | 1.0 | 0.0 | 0.0 | |
| &nbsp;&nbsp;heldout-v1 th | 1.0 | 0.0 | 0.0 | |
| mechanics-heldout-v2 (harder) (HELD-OUT) | 1.0 | 0.0 | 0.0 | 0 |
| &nbsp;&nbsp;heldout-v2 en | 1.0 | 0.0 | 0.0 | |
| &nbsp;&nbsp;heldout-v2 th | 1.0 | 0.0 | 0.0 | |

Misses in mechanics-heldout-v1 (gold triples not produced):
- A dolphin is a mammal. -> a dolphin/is-a/a mammal/pos
- A lemon is a fruit. -> a lemon/is-a/a fruit/pos
- A violin is an instrument. -> a violin/is-a/an instrument/pos
- A scorpion is not an insect. -> a scorpion/is-a/an insect/neg
- Whales are mammals. -> whales/is-a/mammals/pos
- Tulips are flowers. -> tulips/is-a/flowers/pos
- Kyoto is in Japan. -> kyoto/is-in/japan/pos
- The Danube is in Europe. -> the danube/is-in/europe/pos
- Chiang Mai is in Thailand. -> chiang mai/is-in/thailand/pos
- A truck has six wheels. -> a truck/has/six wheels/pos
- A guitar has strings. -> a guitar/has/strings/pos
- Cats have whiskers. -> cats/has/whiskers/pos
- Frogs do not have feathers. -> frogs/has/feathers/neg
- Ice can melt. -> ice/can/melt/pos
- Fire can spread. -> fire/can/spread/pos
- Cows produce milk. -> cows/produces/milk/pos
- Smoking causes cancer. -> smoking/causes/cancer/pos
- A seed needs sunlight. -> a seed/needs/sunlight/pos
- A kettle uses electricity. -> a kettle/uses/electricity/pos
- A lion is a cat and a wolf is a dog. -> a lion/is-a/a cat/pos; a wolf/is-a/a dog/pos
- โลมาปากขวด เป็น สัตว์เลี้ยงลูกด้วยนม -> โลมาปากขวด/is-a/สัตว์เลี้ยงลูกด้วยนม/pos
- มะนาว เป็น ผลไม้ -> มะนาว/is-a/ผลไม้/pos
- แมงป่อง ไม่เป็น แมลง -> แมงป่อง/is-a/แมลง/neg
- เกียวโต อยู่ ญี่ปุ่น -> เกียวโต/is-in/ญี่ปุ่น/pos
- ภูเก็ต อยู่ ภาคใต้ -> ภูเก็ต/is-in/ภาคใต้/pos
- เรือดำน้ำ คือ เรือใต้น้ำ -> เรือดำน้ำ/means/เรือใต้น้ำ/pos
- โรงพยาบาล คือ สถานที่รักษาคนป่วย -> โรงพยาบาล/means/สถานที่รักษาคนป่วย/pos

Misses in mechanics-heldout-v2 (harder) (gold triples not produced):
- A small ferret is a mammal. -> a small ferret/is-a/a mammal/pos
- Orcas are large mammals. -> orcas/is-a/large mammals/pos
- The old bridge is in Hanoi. -> the old bridge/is-in/hanoi/pos
- A sailboat has one mast. -> a sailboat/has/one mast/pos
- Owls can see in the dark. -> owls/can/see in the dark/pos
- A pelican is a bird. A koala is a mammal. -> a koala/is-a/a mammal/pos; a pelican/is-a/a bird/pos
- Lima is in Peru. Quito is in Ecuador. -> lima/is-in/peru/pos; quito/is-in/ecuador/pos
- A spider is not a mammal. A bat is a mammal. -> a bat/is-a/a mammal/pos; a spider/is-a/a mammal/neg
- Honey bees produce wax. -> honey bees/produces/wax/pos
- Wind turbines need steady wind. -> wind turbines/needs/steady wind/pos
- โลมาปากขวดเป็นสัตว์เลี้ยงลูกด้วยนม -> โลมาปากขวด/is-a/สัตว์เลี้ยงลูกด้วยนม/pos
- ลำไยเป็นผลไม้ -> ลำไย/is-a/ผลไม้/pos
- แมงมุมไม่เป็นแมลง -> แมงมุม/is-a/แมลง/neg
- หัวหินอยู่ประเทศไทย -> หัวหิน/is-in/ประเทศไทย/pos
- โรงเรียนคือสถานที่เรียนหนังสือ -> โรงเรียน/means/สถานที่เรียนหนังสือ/pos
- เรือยนต์ คือ เรือที่ใช้เครื่องยนต์ -> เรือยนต์/means/เรือที่ใช้เครื่องยนต์/pos
- ค้างคาวเป็นสัตว์เลี้ยงลูกด้วยนม. ลำไยเป็นผลไม้ -> ค้างคาว/is-a/สัตว์เลี้ยงลูกด้วยนม/pos; ลำไย/is-a/ผลไม้/pos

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

Small n (28 scenarios, doc-level split by sha256 parity). Treat as a smoke baseline, not a benchmark.

## Integrity

- frozen/pinned files unchanged vs manifest: True
- doc-level split mismatches: 0 of 28 items
- held-out verbatim hits in frozen corpus, dev set or sources: 0
- held-out named-entity hits: 0

Limits: all sets are AI-authored and not human-validated; no L1 claim should rest on them alone.
