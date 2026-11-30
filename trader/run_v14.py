# crypto trend v14 dev run. prereg_v14.json. AI-authored / not human-validated
import pandas as pd, numpy as np, json, hashlib, sys
P=json.load(open('trader/prereg_v14.json')) if False else None
H=hashlib.sha256(open('trader/prereg_v14.json','rb').read()).hexdigest()[:12]
px=pd.concat({s:pd.read_csv(f'/tmp/bn/{s}.csv',index_col=0,parse_dates=True)['close'] for s in ['BTCUSDT','ETHUSDT']},axis=1)
r=px.pct_change()
def sig(px):
    s=sum(np.sign(px/px.shift(n)-1) for n in (21,63,252))/3
    return s
def run(mode,mult=1.0,cols=None,series=None):
    p=px if cols is None else px[cols]; rr=p.pct_change()
    s=sig(p) if mode=='S2' else (p*0+1)
    if series is not None: pass
    vol=rr.rolling(60).std().clip(lower=0.02/np.sqrt(252))*np.sqrt(252)
    w=(s*0.10/vol/len(p.columns)).clip(-3,3)
    w=w.iloc[::7].reindex(w.index).ffill()           # weekly rebalance
    pos=w.shift(1)
    dW=pos.diff().abs().fillna(0)
    cost=(dW*15*mult/1e4).sum(axis=1)+(-pos.clip(upper=0)).sum(axis=1)*0.10*mult/365
    net=(pos*rr).sum(axis=1)-cost
    net=net['2018-09-01':'2022-12-31']
    return net
def sh(x): return x.mean()/x.std()*np.sqrt(365)
rng=np.random.default_rng(14)
def boot(x,B=4000,bl=21):
    x=x.values; n=len(x); m=x-x.mean(); out=[]
    for _ in range(B):
        idx=np.concatenate([np.arange(a,a+bl)%n for a in rng.integers(0,n,n//bl+1)])[:n]; out.append(m[idx].mean())
    return float((np.array(out)>=x.mean()).mean())
n1=run('S2'); n2=run('S2',2); n3=run('S2',3); lo=run('LO')
res={'prereg_sha':H,'sharpe':{'1x':sh(n1),'2x':sh(n2),'3x':sh(n3)},'long_only':sh(lo),'ann_ret':n1.mean()*365,'vol':n1.std()*np.sqrt(365)}
res['boot_p']=boot(n1)
# circular shift null
base=pd.concat({s:px[s] for s in px},axis=1); rr=px.pct_change(); null=[]
sg=sig(px); vol=rr.rolling(60).std().clip(lower=0.02/np.sqrt(252))*np.sqrt(252)
w=(sg*0.10/vol/2).clip(-3,3); w=w.iloc[::7].reindex(w.index).ffill(); pos=w.shift(1)
dW=pos.diff().abs().fillna(0); cost=(dW*15/1e4).sum(axis=1)+(-pos.clip(upper=0)).sum(axis=1)*0.10/365
G=(pos*rr).sum(axis=1); idx=G['2018-09-01':'2022-12-31'].index
for _ in range(200):
    k=int(rng.integers(30,len(G)-30)); g=pd.Series(np.roll(G.values,k),index=G.index)
    null.append(sh((g-cost)[idx]))
res['null_p975']=float(np.percentile(null,97.5))
res['single']={c:sh(run('S2',1,[c])) for c in px.columns}
res['single_LO']={c:sh(run('LO',1,[c])) for c in px.columns}
res['years']={str(y):float(((1+n1[str(y)]).prod()-1)) for y in range(2018,2023)}
res['btc_bh_sharpe']=sh(px['BTCUSDT'].pct_change()['2018-09-01':'2022-12-31'])
g=res
gates={'C1':g['sharpe']['1x']>=0.40,'C2':g['boot_p']<0.05,'C3':g['sharpe']['1x']>g['null_p975'],'C4':g['sharpe']['1x']>g['long_only'],'C5':g['sharpe']['2x']>=0,'C6':all(v>0 for v in g['single'].values())}
res['gates']={k:bool(v) for k,v in gates.items()}; res['pass']=all(gates.values())
print(json.dumps(res,indent=1)); json.dump(res,open('trader/ledger/res_v14.json','w'),indent=1)
