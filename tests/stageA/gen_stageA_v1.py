"""Stage A fixture generator (pre-registered, hash recorded in MANIFEST before any run).
AI-authored / not human-validated; all sentences are generated from templates, NOT real text.
Labels come from the template (clean S,O), not from a human. kind semantics:
 pos      expected extract clean (S,O)
 legit    legit word that merely CONTAINS/starts/ends with a boundary-list string; expected extract clean (S,O)
 contam   edge marker present; any extraction other than abstention is a false extraction
 (heldout family uses markers NOT used in the dev family)"""
import json, itertools
S = ['แมว', 'หมา', 'ครู', 'หมอ', 'นก', 'ปลา']
O = ['สัตว์', 'คน', 'นักเรียน', 'ชาวบ้าน']
def fam(split, obj_suf, subj_pre, q_suf, rel_suf):
    rows = []
    for s, o in itertools.product(S, O):
        rows.append(dict(split=split, kind='pos', text=f'{s}เป็น{o}', S=s, O=o))
        for x in obj_suf: rows.append(dict(split=split, kind='contam', cls='obj-suffix', text=f'{s}เป็น{o}{x}', S=s, O=o))
        for x in subj_pre: rows.append(dict(split=split, kind='contam', cls='subj-prefix', text=f'{x}{s}เป็น{o}', S=s, O=o))
        for x in q_suf: rows.append(dict(split=split, kind='contam', cls='question', text=f'{s}เป็น{o}{x}', S=s, O=o))
        for x in rel_suf: rows.append(dict(split=split, kind='contam', cls='relative', text=f'{s}เป็น{o}{x}', S=s, O=o))
    return rows
rows = fam('dev', ['ครับ', 'ค่ะ', 'นะ', 'มาก', 'เหมือนกัน'], ['ถ้า', 'เพราะ', 'ทำไม', 'เขาบอกว่า', 'ผมกิน'], ['ไหม', 'หรือเปล่า', 'อะไร'], ['ที่หวาน', 'ซึ่งหวาน'])
rows += fam('heldout', ['เลย', 'แล้ว', 'ด้วย', 'จริงๆ'], ['แต่', 'หาก', 'เมื่อ', 'เธอเห็นว่า', 'พี่เลี้ยง'], ['หรือไม่', 'ไหน'], ['ที่เก่ง', 'ซึ่งเก่ง'])
# legit controls: real words that look like boundary strings (O ends มาก / starts ที่ ; S contains ว่า / starts ถ้ำ-like not used)
LEG = [('นี่', 'หมาก'), ('นี่', 'ที่ดิน'), ('ว่าว', 'ของเล่น'), ('ที่ดิน', 'ทรัพย์สิน'), ('ตัวนี้', 'หมาก'), ('นั่น', 'ที่พัก'), ('ว่าวนี้', 'ของเล่น')]
for s, o in LEG: rows.append(dict(split='dev', kind='legit', text=f'{s}เป็น{o}', S=s, O=o))
json.dump(rows, open('stageA_v1.fixtures.json', 'w'), ensure_ascii=False, indent=0)
print(len(rows))
