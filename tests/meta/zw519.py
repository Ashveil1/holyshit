#!/usr/bin/env python3
"""#519 ZWSP bypass check (AI-authored, diagnostic). ZWSP inserted at every codepoint position of each ABSTAIN input of
test_agent_negation_polarity.py; compares plain-input and ZWSP-input triples on the v14 candidate and master.
usage: zw519.py V14BIN MASTERBIN ABSTAIN_LIST_FILE(one per line) OUT.json"""
import sys,json,os
V14,MAS,LST,OUT=sys.argv[1:5]
sys.argv=['x',V14,'/dev/null']
src=open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'run_B.py'),encoding='utf8').read().rsplit('\nmain()',1)[0]
ns={'__file__':os.path.abspath('run_B.py')}; exec(src,ns)
ZW='\u200b'
def trip(b,s):
    ns['BIN']=b; return ns['readings'](s)['triples']
res=[]
for s in [l.rstrip('\n') for l in open(LST,encoding='utf8') if l.strip()]:
    pb,pm=trip(V14,s),trip(MAS,s); pos=[]
    for i in range(1,len(s)):
        v=s[:i]+ZW+s[i:]; tv=trip(V14,v)
        pos.append({'i':i,'triples':tv,'master':trip(MAS,v)})
    res.append({'s':s,'plain_v14':pb,'plain_master':pm,'positions':pos})
json.dump(res,open(OUT,'w'),ensure_ascii=False,indent=1)
for r in res:
    nb=[p for p in r['positions'] if p['triples'] and not r['plain_v14']]
    print(r['s'],'plain v14',r['plain_v14'],'plain master',r['plain_master'],'| positions that extract on v14 where plain abstains:',len(nb),'of',len(r['positions']))
    for p in nb[:2]: print('   e.g.',p['i'],p['triples'])
