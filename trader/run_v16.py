# cross-sectional crypto v16 dev run. prereg_v16.json. AI-authored / not human-validated
import pandas as pd, numpy as np, json, hashlib, os
H=hashlib.sha256(open('trader/prereg_v16.json','rb').read()).hexdigest()[:12]
C={};Q={};F={}
for f in os.listdir('/tmp/fut'):
    if not f.endswith('.json'): continue
    j=json.load(open('/tmp/fut/'+f)); s=f[:-5]
    if len(j['k'])<30: continue
    k=pd.DataFrame(j['k'],columns=['d','c','q']).drop_duplicates('d').set_index('d'); k.index=pd.to_datetime(k.index)
    C[s]=k['c'];Q[s]=k['q']
    if j['f']:
        fd=pd.DataFrame(j['f'],columns=['d','r']).groupby('d')['r'].sum(); fd.index=pd.to_datetime(fd.index); F[s]=fd
px=pd.DataFrame(C).sort_index(); px=px.reindex(pd.date_range(px.index.min(),px.index.max())); qv=pd.DataFrame(Q).reindex(px.index); fu=pd.DataFrame(F).reindex(px.index)
r=px.pct_change(fill_method=None).fillna(0); fund=fu.fillna(0)
hist=px.notna().cumsum(); vol90=qv.rolling(90,min_periods=60).mean()
car=fu.rolling(14,min_periods=7).mean(); mom=px/px.shift(28)-1
dates=px.index; start=int(dates.searchsorted(pd.Timestamp('2019-12-20'))); reb=dates[start::7]
def weights(sig,rand=None):
    W=pd.DataFrame(0.0,index=dates,columns=px.columns)
    for t in reb:
        i=dates.get_loc(t); p=dates[i-1]
        ok=(hist.loc[p]>=120)&px.loc[p].notna()&vol90.loc[p].notna()&(sig.loc[p].notna() if sig is not None else True)
        top=vol90.loc[p][ok].nlargest(10).index
        if len(top)<8: continue
        if rand is not None:
            pick=rand.permutation(top); lo,sh_=pick[:3],pick[3:6]; longs,shorts=lo,sh_
        else:
            s=sig.loc[p,top].sort_values(); 
            if sig is car: longs,shorts=s.index[:3],s.index[-3:]
            else: longs,shorts=s.index[-3:],s.index[:3]
        W.loc[t,longs]=1/6; W.loc[t,shorts]=-1/6
    isr=pd.Series(dates.isin(reb),index=dates)
    return W.where(isr).ffill().fillna(0)
def netp(W,mult=1.0):
    pos=W.shift(1).fillna(0); dW=pos.diff().abs().fillna(0)
    return (pos*r).sum(axis=1)-(pos*fund).sum(axis=1)-dW.sum(axis=1)*10*mult/1e4
S,E='2020-01-01','2022-12-31'
def sh(x): return x.mean()/x.std()*np.sqrt(365)
rng=np.random.default_rng(16)
def boot(x,B=4000,bl=21):
    a=x.values;n=len(a);m=a-a.mean();o=[]
    for _ in range(B):
        idx=np.concatenate([np.arange(s,s+bl)%n for s in rng.integers(0,n,n//bl+1)])[:n];o.append(m[idx].mean())
    return float((np.array(o)>=a.mean()).mean())
rn=[sh(netp(weights(None,np.random.default_rng(1000+i)))[S:E]) for i in range(200)]
p975=float(np.percentile(rn,97.5)); out={'prereg_sha':H,'n_symbols':int(px.shape[1]),'random_null_p975':p975,'random_null_mean':float(np.mean(rn))}
for name,sig in [('XS_CARRY',car),('XS_MOM',mom)]:
    W=weights(sig); n1=netp(W)[S:E]; n2=netp(W,2)[S:E]; n3=netp(W,3)[S:E]
    cum=(1+n1).cumprod(); dd=float((cum/cum.cummax()-1).min())
    yrs={str(y):float((1+n1[str(y)]).prod()-1) for y in range(2020,2023)}
    g=(W.shift(1).fillna(0)*r).sum(axis=1)[S:E]; fcost=-(W.shift(1).fillna(0)*fund).sum(axis=1)[S:E]
    res={'sharpe':{'1x':sh(n1),'2x':sh(n2),'3x':sh(n3)},'ann_ret':float(n1.mean()*365),'vol':float(n1.std()*np.sqrt(365)),'maxdd':dd,'boot_p':boot(n1),'years':yrs,'price_pnl_ann':float(g.mean()*365),'funding_pnl_ann':float(fcost.mean()*365)}
    G={'C1':res['sharpe']['1x']>=0.5,'C2':res['boot_p']<0.025,'C3':res['sharpe']['1x']>p975,'C4':res['sharpe']['2x']>=0,'C5':sum(v>0 for v in yrs.values())>=2,'C6':dd>=-0.25}
    res['gates']={k:bool(v) for k,v in G.items()}; res['pass']=all(G.values()); out[name]=res
print(json.dumps(out,indent=1)); json.dump(out,open('trader/ledger/res_v16.json','w'),indent=1)
