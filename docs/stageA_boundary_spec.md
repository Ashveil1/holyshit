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

## Proposed rules (revised after GPT/Claude review; advisors are non-authoritative)
Candidate S/O below mean substrings the extractor proposes, not grammatical subject/object.
Split by what the marker means, because the two groups are different policies:

A. Not an assertion, veto is principled (strict subset of master, log rule id):
| id | marker | position | note |
|----|--------|----------|------|
| A1 | ไหม, หรือไม่, หรือเปล่า, อะไร, ไหน | after O head | questions. Controls: O = ไหม (silk) as noun e.g. "นี่เป็นไหม" is ambiguous; keep unresolved |
| A2 | ถ้า, หาก, เพราะ, เมื่อ, ทำไม | start of S | conditional/causal/temporal/interrogative scope dropped. Control: word starting with marker string followed by word-continuing char (เมื่อย-, หากิน-); ถ้ำ differs by diacritic, exact-match test only if tone marks preserved |
| A3 | แต่ | start of S | ambiguous (contrastive; S probably holds a preceding clause); veto or truncate S, undecided |
| A4 | บอกว่า, คิดว่า, เห็นว่า | inside S, S is a reported clause | S = เขาบอกว่าฝน, so a suffix test is wrong; needs "marker occurs in S" rule. Controls: word merely containing ว่า (ว่าว) must not match |

B. Narrower or scope-changed assertion, veto vs truncate vs keep is a TASK POLICY, undecided, not implemented:
| id | marker | note |
|----|--------|------|
| B1 | มาก, เลย, เหมือนกัน, แล้ว, ด้วย after O | degree/emphasis/additive/aspect; แล้ว changes truth conditions. Not one class. Controls: หมาก (ends มาก), เลยเถิด |
| B2 | ที่, ซึ่ง after O head | relative clause may be a valid narrower fact. Controls: ที่ดิน, ที่นอน, ที่นี่, ที่สุด (not relativisers) |

Guard design (two part): (a) character-class check around the marker (next char must not be a Thai
mid-word vowel/tone mark, reuse `_THAI_MIDWORD`), no lexicon; (b) lexicon override only as a secondary
safeguard once the pinned words_th.txt is available. Ship only rules where (a) alone is adequate.
Expect (b) to suppress many true vetoes for short markers (แต่, ที่, มาก); measure the abstain rate first.
Politeness particles ครับ/ค่ะ/นะ: master already tolerates them in the fixtures; not a rule here.
Missing control class to add: multi-relation sentences and relation words inside carriers (เป็นต้น),
and which relation occurrence is taken, to verify no interaction with `_rel_free`.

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
