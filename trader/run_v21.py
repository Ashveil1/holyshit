# tail-risk forecast v21. prereg_v21.json. AI-authored / not human-validated EXPLORATORY (dev data seen earlier)
import numpy as np, pandas as pd, json, hashlib, warnings
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import roc_auc_score
warnings.filterwarnings('ignore')
H=hashlib.sha256(open('trader/prereg_v21.json','rb').read()).hexdigest()[:12]
ff=pd.read_csv('/tmp/kf/F-F_Research_Data_Factors_daily.csv',skiprows=4,index_col=0).dropna()
ff=ff[ff.index.astype(str).str.len()==8]; ff.index=pd.to_datetime(ff.index.astype(str),format='%Y%m%d'); ff=ff.astype(float)/100
ff=ff.loc['1990-01-02':'2020-12-31']; mkt=ff['Mkt-RF']+ff['RF']; rf=ff['RF']; idx=ff.index; N=len(idx)
def fred(s): return pd.read_csv(f'/tmp/{s}.csv',index_col=0,parse_dates=True).iloc[:,0].replace('.',np.nan).astype(float)
vix=fred('VIXCLS').reindex(idx).ffill(); baa=fred('BAA10Y').reindex(idx).ffill()
lv=np.log(vix/100)
def lrv(n): return 0.5*np.log((mkt**2).rolling(n,min_periods=n).mean().clip(lower=1e-8))
lvl=(1+mkt).cumprod(); dd_depth=lvl/lvl.rolling(252,min_periods=252).max()-1
F={'v5':lrv(5),'v21':lrv(21),'vix':lv,'dvix5':lv-lv.shift(5),'dd':dd_depth,'dbaa20':baa-baa.shift(20)}
F={k:v.shift(1) for k,v in F.items()}                 # all features lagged one further day (prereg)
cols={'B1':['v5','v21'],'B2':['v5','v21','vix','dvix5'],'M':['v5','v21','vix','dvix5','dd','dbaa20']}
cum=(1+mkt).rolling(5).apply(np.prod,raw=True)-1       # return over t-4..t
fwd=cum.shift(-6)                                      # return over days t+2..t+6
y=(fwd<-0.03).astype(float).where(fwd.notna())
X={m:pd.concat([F[c] for c in cs],axis=1) for m,cs in cols.items()}
years=range(1995,2021); P={m:pd.Series(np.nan,index=idx) for m in list(cols)+['B0']}
for yr in years:
    te=np.where(idx.year==yr)[0]; tr_end=te[0]-7          # purge: t+6 <= refit date
    for m in cols:
        d=pd.concat([X[m],y],axis=1).iloc[:tr_end+1].dropna()
        sc=StandardScaler().fit(d.iloc[:,:-1].values); clf=LogisticRegression(C=1.0,max_iter=1000).fit(sc.transform(d.iloc[:,:-1].values),d.iloc[:,-1].values)
        Xt=X[m].iloc[te]; ok=Xt.notna().all(axis=1).values
        pr=np.full(len(te),np.nan); pr[ok]=clf.predict_proba(sc.transform(Xt[ok].values))[:,1]; P[m].iloc[te]=pr
    dd0=y.iloc[:tr_end+1].dropna(); P['B0'].iloc[te]=dd0.mean()
ok=y.notna()&P['M'].notna()&P['B2'].notna()&P['B1'].notna()&(idx>=pd.Timestamp('1995-01-03'))
yy=y[ok]
def ll(p): p=p[ok].clip(1e-6,1-1e-6); return -(yy*np.log(p)+(1-yy)*np.log(1-p))
L={m:ll(P[m]) for m in P}
d=L['B2']-L['M']
rng=np.random.default_rng(21)
def boot(x,bl=21,B=4000):
    a=x.values;n=len(a);m=a-a.mean();o=[]
    for _ in range(B):
        ix=np.concatenate([np.arange(s,s+bl)%n for s in rng.integers(0,n,n//bl+1)])[:n];o.append(m[ix].mean())
    return float((np.array(o)>=a.mean()).mean())
def brier_skill(m,ref): b=lambda p:((P[p][ok]-yy)**2).mean(); return float(1-b(m)/b(ref))
eps=[('2008-09-01','2009-06-30'),('2020-02-01','2020-06-30')]
def drop(a,b): 
    k=~((d.index>=a)&(d.index<=b)); return d[k]
res={'prereg_sha':H,'oos_days':int(ok.sum()),'events_overlapping_days':int(yy.sum()),'base_rate':float(yy.mean()),
 'logloss':{m:float(L[m].mean()) for m in L},
 'primary':{'mean_d_B2_minus_M':float(d.mean()),'p_block21':boot(d),'p_block10':boot(d,10),'p_block60':boot(d,60),
   'leave_out':{f'{a}..{b}':{'mean_d':float(drop(a,b).mean()),'p':boot(drop(a,b))} for a,b in eps}},
 'secondary':{'brier_skill_M_vs_B2':brier_skill('M','B2'),'brier_skill_B2_vs_B1':brier_skill('B2','B1'),'brier_skill_B1_vs_B0':brier_skill('B1','B0'),
   'auc':{m:float(roc_auc_score(yy,P[m][ok])) for m in ['B1','B2','M']}}}
res['primary']['pass']=bool(res['primary']['mean_d_B2_minus_M']>=0.0005 and res['primary']['p_block21']<0.05 and all(v['mean_d']>0 for v in res['primary']['leave_out'].values()))
# descriptive portfolio
def expo(pser):
    p=pser.copy(); g=pd.Series(1.0,index=idx); v=p.values
    for i in range(N):
        if np.isnan(v[i]): continue
        hist=v[:i][~np.isnan(v[:i])]
        if len(hist)<250: continue
        q=(hist<v[i]).mean(); g.iloc[i]=[1.0,0.75,0.5,0.25,0.0][min(int(q*5),4)] if False else [1.0,0.75,0.5,0.25,0.0][min(int(q*5),4)]
    return g
def port(g,mult=1.0):
    e=g.shift(2).fillna(1.0)          # decision at close t (features lagged), earns from t+2
    tr=e.diff().abs().fillna(0)
    return (e*mkt+(1-e)*rf-tr*1e-4*mult)['1995-01-03':'2020-12-31'], e['1995-01-03':'2020-12-31']
def sh(x): return float((x-rf.reindex(x.index)).mean()/(x-rf.reindex(x.index)).std()*np.sqrt(252))
def mdd(x): c=(1+x).cumprod(); return float((c/c.cummax()-1).min())
pf={}
for m in ['B2','M']:
    s,e=port(expo(P[m])); pf[m]={'sharpe_excess':sh(s),'maxdd':mdd(s),'mean_exposure':float(e.mean()),'turnover_per_year':float(e.diff().abs().sum()/(len(e)/252))}
    if m=='M': sM,eM=s,e
bh=mkt['1995-01-03':'2020-12-31']; pf['buy_hold']={'sharpe_excess':sh(bh),'maxdd':mdd(bh)}
static=pf['M']['mean_exposure']*mkt+(1-pf['M']['mean_exposure'])*rf; static=static['1995-01-03':'2020-12-31']; pf['static_at_M_mean_exposure']={'sharpe_excess':sh(static),'maxdd':mdd(static)}
pl=[]
for _ in range(200):
    k=int(rng.integers(60,len(eM)-60)); e2=pd.Series(np.roll(eM.values,k),index=eM.index)
    r2=(e2*mkt['1995-01-03':'2020-12-31']+(1-e2)*rf['1995-01-03':'2020-12-31']); pl.append(sh(r2))
pf['placebo_shift_M_sharpe_mean_p975']=[float(np.mean(pl)),float(np.percentile(pl,97.5))]
res['portfolio_descriptive']=pf
print(json.dumps(res,indent=1)); json.dump(res,open('trader/ledger/res_v21.json','w'),indent=1)
