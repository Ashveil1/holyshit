# broad crypto trend v15 dev run. prereg_v15.json. AI-authored / not human-validated
import pandas as pd, numpy as np, json, hashlib, os
H=hashlib.sha256(open('trader/prereg_v15.json','rb').read()).hexdigest()[:12]
C={};Q={}
for f in os.listdir('/tmp/bn2'):
    if not f.endswith('.csv'): continue
    d=pd.read_csv('/tmp/bn2/'+f,index_col=0,parse_dates=True)
    d=d[~d.index.duplicated()]
    if len(d)<2: continue
    C[f[:-4]]=d['close'];Q[f[:-4]]=d['qv']
px=pd.DataFrame(C).sort_index(); qv=pd.DataFrame(Q).sort_index()
px=px[px.index>='2017-08-17']; qv=qv.reindex(px.index)
r=px.pct_change(fill_method=None)
sg=sum(np.sign(px/px.shift(n)-1) for n in (21,63,252))/3
vol=r.rolling(60,min_periods=40).std().clip(lower=0.02/np.sqrt(252))*np.sqrt(252)
hist=px.notna().cumsum(); vol90=qv.rolling(90,min_periods=60).mean()
dates=px.index; reb=dates[300::7]
K=10
def weights(mode):
    W=pd.DataFrame(0.0,index=dates,columns=px.columns)
    for t in reb:
        i=dates.get_loc(t); prev=dates[i-1]
        ok=(hist.loc[prev]>=300)&px.loc[prev].notna()&vol90.loc[prev].notna()
        top=vol90.loc[prev][ok].nlargest(K).index
        s=sg.loc[prev,top] if mode=='S2' else pd.Series(1.0,index=top)
        W.loc[t,top]=(s*0.10/vol.loc[prev,top]/K).clip(-3,3).fillna(0)
        W.loc[t,W.columns.difference(top)]=0.0
    isr=pd.Series(dates.isin(reb),index=dates)
    return W.where(isr).ffill().fillna(0)
def sh(x): return x.mean()/x.std()*np.sqrt(365)
S,E='2019-01-01','2022-12-31'
rr=r.fillna(0)
def net(W,mult=1.0):
    pos=W.shift(1).fillna(0); dW=pos.diff().abs().fillna(0)
    cost=dW.sum(axis=1)*20*mult/1e4+(-pos.clip(upper=0)).sum(axis=1)*0.10*mult/365
    g=(pos*rr).sum(axis=1)
    return g,cost
W2=weights('S2'); WL=weights('LO')
g,c=net(W2); n1=(g-c)[S:E]
n2=(lambda gc:(gc[0]-gc[1])[S:E])(net(W2,2)); n3=(lambda gc:(gc[0]-gc[1])[S:E])(net(W2,3))
gl,cl=net(WL); lo=(gl-cl)[S:E]
rng=np.random.default_rng(15)
def boot(x,B=4000,bl=21):
    a=x.values;n=len(a);m=a-a.mean();o=[]
    for _ in range(B):
        idx=np.concatenate([np.arange(s,s+bl)%n for s in rng.integers(0,n,n//bl+1)])[:n];o.append(m[idx].mean())
    return float((np.array(o)>=a.mean()).mean())
nulls=[]
for _ in range(200):
    k=int(rng.integers(30,len(g)-30)); gg=pd.Series(np.roll(g.values,k),index=g.index)
    nulls.append(sh((gg-c)[S:E]))
yrs={str(y):float((1+n1[str(y)]).prod()-1) for y in range(2019,2023)}
btc=px['BTCUSDT'].pct_change()[S:E]
sel=[]
for t in reb[(reb>=S)&(reb<=E)][::26]:
    sel.append([str(t.date()),list(W2.loc[t][W2.loc[t]!=0].index[:10])])
res={'prereg_sha':H,'n_symbols':int(px.shape[1]),'sharpe':{'1x':sh(n1),'2x':sh(n2),'3x':sh(n3)},'long_only':sh(lo),
'btc_bh':sh(btc),'ann_ret':float(n1.mean()*365),'vol':float(n1.std()*np.sqrt(365)),'boot_p':boot(n1),'null_p975':float(np.percentile(nulls,97.5)),'years':yrs,
'avg_turn_per_year':float(W2.shift(1).diff().abs().sum(axis=1)[S:E].mean()*365),'sample_picks':sel[:4]}
G={'C1':res['sharpe']['1x']>=0.4,'C2':res['boot_p']<0.05,'C3':res['sharpe']['1x']>res['null_p975'],'C4':res['sharpe']['1x']>res['long_only'],'C5':res['sharpe']['2x']>=0,'C6':sum(v>0 for v in yrs.values())>=3}
res['gates']={k:bool(v) for k,v in G.items()};res['pass']=all(G.values())
print(json.dumps(res,indent=1)); json.dump(res,open('trader/ledger/res_v15.json','w'),indent=1)
