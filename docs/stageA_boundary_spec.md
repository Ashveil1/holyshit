# Stage A: token-boundary veto spec (DRAFT, no core change)
AI-authored / not human-validated. Template results only; no real text used.

## What the extractor actually does (agent/core.holy `_thai_unspaced`)
There is no segmenter. For an unspaced Thai sentence it finds a relation word
(เป็น/ไม่เป็น/อยู่/คือ) by substring, takes everything before it as subject and
everything after as object. Only checks: the relation occurrence is not inside a
lexicon carrier word (`_rel_free`), the object does not begin with a Thai
mid-word vowel/tone mark, the subject does not end with an aux word,
and for อยู่ the object does not begin with an orientation word. Spaced input uses
space splitting. Lexical data in the repo = relation-word carriers only (reduced
from PyThaiNLP words_th.txt, sha256 35f65d43...), a plain word list with no POS.

## Consequence
"Token boundary" cannot be asserted from existing machinery. A veto on a marker
string at the edge of S or O is a SUBSTRING rule. It is only safe where the
substring is known not to be part of a longer legitimate word.

## Proposed vetoes (strict subset of master output; abstain, log rule id)
| id | edge | marker list (dev) | legit control that must still extract |
|----|------|-------------------|----------------------------------------|
| V1 | S starts with | ถ้า, เพราะ, ทำไม, เมื่อ, หาก, แต่ | ถ้ำ-type look-alikes, ว่าว not V1 |
| V2 | S ends with / begins "...ว่า" complementizer | บอกว่า, คิดว่า, เห็นว่า (suffix of S) | ว่าว (kite) as S |
| V3 | O ends with | มาก, เหมือนกัน, เลย, แล้ว, ด้วย | หมาก (O = a word ending in มาก) |
| V4 | O head followed by | ไหม, หรือไม่, หรือเปล่า, อะไร, ไหน | none known; check ไหมม้า-type |
| V5 | O head followed by relativiser | ที่, ซึ่ง | ที่ดิน as O start must NOT trigger |
Each veto needs a lexicon-membership guard: the edge match is overridden (no veto) when the
full edge-containing string or its tail is a known word in the pinned list. That needs the
words_th file (sha 35f65d43), which is NOT in the repo; until it is, V3 and V5 cannot be made safe.

## Terminology
"template-target mismatch": extracted (S,O) differs from the template's clean (S,O).
It is NOT shown to be a false statement. Relative clauses (สัตว์ที่หวาน) may be a valid narrower
fact; some suffixes (มาก, เลย) change scope; questions (ไหม) are not assertions. Whether each
class should be vetoed vs kept as a narrower fact is a task decision, not settled here.

## Fixture status
dev family: used to design. held-out family: EXPOSED (its errors shaped the design); kept as
regression coverage only. No genuinely unseen assessment set exists yet.

## Unresolved
- Pinned words_th.txt absent; guard unbuildable.
- Real source-grounded Thai text absent.
- Policy per class (veto, keep narrower, or truncate O) undecided.
- Aux-ending subject (existing check) overlaps V1/V2.
