# credit/vol dislocation v17d dev run. prereg_v17d.json. AI-authored / not human-validated
import pandas as pd, numpy as np, json, hashlib, sys
HOLD = len(sys.argv)>1 and sys.argv[1]=='hold'
H=hashlib.sha256(open('trader/prereg_v17d.json','rb').read()).hexdigest()[:12]
def fred(s): return pd.read_csv(f'/tmp/{s}.csv',index_col=0,parse_dates=True).iloc[:,0].replace('.',np.nan).astype(float)
b=fred('BAA10Y'); v=fred('VIXCLS')
ff=pd.read_csv('/tmp/kf/F-F_Research_Data_Factors_daily.csv',skiprows=4,index_col=0).dropna()
ff=ff[ff.index.astype(str).str.len()==8]; ff.index=pd.to_datetime(ff.index.astype(str),format='%Y%m%d'); ff=ff.astype(float)/100
mkt=ff['Mkt-RF']+ff['RF']; rf=ff['RF']
df=pd.concat([b,v],axis=1,keys=['b','v']).dropna(); df=df[df.index>='1990-01-02']
df=df.reindex(mkt.index.union(df.index)).ffill().reindex(mkt.index)
df=df[df.index>='1990-01-02']
lb,lv=np.log(df['b']),np.log(df['v']); W=1260
z=pd.Series(np.nan,index=df.index)
fri=df.index[df.index.dayofweek==4]
for t in fri:
    i=df.index.get_loc(t)
    if i<W: continue
    x=lv.iloc[i-W+1:i+1].values; y=lb.iloc[i-W+1:i+1].values
    B=np.polyfit(x,y,1); res=y-np.polyval(B,x); z[t]=res[-1]/res.std()
sig=(z.ffill()>1).where(z.ffill().notna(),False)   # True = cash
on=(~sig).shift(1).fillna(True)                    # execution lag
def run(mask,mult=1.0):
    tog=mask.astype(int).diff().abs().fillna(0)
    return (mask*mkt.reindex(mask.index)+(~mask)*rf.reindex(mask.index))-tog*5*mult/1e4
if HOLD: S,E='2013-01-01','2026-11-30'
else: S,E='1995-01-02','2012-12-31'
def sh(x): return x.mean()/x.std()*np.sqrt(252)
bh=mkt[S:E]; s1=run(on)[S:E]; s2=run(on,2)[S:E]; s3=run(on,3)[S:E]
rng=np.random.default_rng(174)
def boot(x,B=4000,bl=21):
    a=x.values;n=len(a);m=a-a.mean();o=[]
    for _ in range(B):
        idx=np.concatenate([np.arange(s,s+bl)%n for s in rng.integers(0,n,n//bl+1)])[:n];o.append(m[idx].mean())
    return float((np.array(o)>=a.mean()).mean())
diff=s1-bh
null=[sh(run(pd.Series(np.roll(on.values,int(rng.integers(60,3000))),index=on.index))[S:E]) for _ in range(200)]
def dd(x): c=(1+x).cumprod(); return float((c/c.cummax()-1).min())
mid=pd.Timestamp('2003-12-31')
res={'prereg_sha':H,'period':[S,E],'sharpe_strategy':{'1x':sh(s1),'2x':sh(s2),'3x':sh(s3)},'sharpe_bh':sh(bh),'diff':sh(s1)-sh(bh),'ann_ret_strategy':float(s1.mean()*252),'ann_ret_bh':float(bh.mean()*252),'maxdd_strategy':dd(s1),'maxdd_bh':dd(bh),'boot_p_diff':boot(diff),'null_p975':float(np.percentile(null,97.5)),'cash_fraction':float((~on[S:E]).mean())}
if not HOLD:
    h1=sh(s1[:mid])-sh(bh[:mid]); h2=sh(s1[mid:])-sh(bh[mid:]); res['half_diffs']=[h1,h2]
    G={'C1':res['diff']>=0.10,'C2':res['boot_p_diff']<0.05,'C3':res['sharpe_strategy']['1x']>res['null_p975'],'C4':res['sharpe_strategy']['2x']>res['sharpe_bh'],'C5':res['maxdd_strategy']>=res['maxdd_bh'],'C6':h1>0 and h2>0}
    res['gates']={k:bool(x) for k,x in G.items()}; res['pass']=all(G.values())
else:
    res['holdout_gate']={'sharpe_gt_bh':bool(res['diff']>0),'p_lt_0.05':bool(res['boot_p_diff']<0.05)}; res['pass']=all(res['holdout_gate'].values())
print(json.dumps(res,indent=1)); json.dump(res,open('trader/ledger/res_v17d'+('_holdout' if HOLD else '')+'.json','w'),indent=1)
