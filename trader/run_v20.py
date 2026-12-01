# vol forecasting v20. prereg_v20.json. AI-authored / not human-validated EXPLORATORY
import numpy as np, pandas as pd, json, hashlib
H=hashlib.sha256(open('trader/prereg_v20.json','rb').read()).hexdigest()[:12]
px=pd.read_csv('/tmp/etf_dev_adjclose.csv',index_col=0,parse_dates=True).sort_index().loc[:'2020-12-31']
A=px.shape[1]; T=len(px); dates=px.index
r=px.pct_change(fill_method=None)
vix=pd.read_csv('/tmp/VIXCLS.csv',index_col=0,parse_dates=True).iloc[:,0].replace('.',np.nan).astype(float).reindex(dates).ffill()
rf=(pd.read_csv('/tmp/dtb3_dev.csv',index_col=0,parse_dates=True).iloc[:,0].replace('',np.nan).astype(float).reindex(dates).ffill()/100).fillna(0)
def lrv(n): return 0.5*np.log((r**2).rolling(n,min_periods=max(1,min(n,3)) if n<5 else max(3,n*2//3)).mean().clip(lower=1e-8))
f1,f5,f21=lrv(1),lrv(5),lrv(21)
ew=r.mean(axis=1); ew2=(ew**2)
m5=0.5*np.log(ew2.rolling(5).mean().clip(lower=1e-8)); m21=0.5*np.log(ew2.rolling(21).mean().clip(lower=1e-8))
lv=np.log(vix/100); dv=lv-lv.shift(5)
fwd=0.5*np.log((r**2).rolling(5).mean().shift(-5).clip(lower=1e-8))
fwd_r2=(r**2).rolling(5).mean().shift(-5).clip(lower=1e-8)
hist=px.notna().cumsum().values
valid=(hist>=252)&np.isfinite(f21.values)&np.isfinite(f5.values)&np.isfinite(f1.values)
def design(X):
    return X
def build(kind,t_idx):
    cols=[f1.values[t_idx],f5.values[t_idx],f21.values[t_idx]]
    if kind=='HARX':
        for s in (m5,m21,lv,dv): cols.append(np.repeat(s.values[t_idx][:,None],A,axis=1))
    return np.stack(cols,axis=2)
yrs=range(2009,2021)
pred={'HAR':np.full((T,A),np.nan),'HARX':np.full((T,A),np.nan)}
for kind in pred:
    for yr in yrs:
        te=np.where(dates.year==yr)[0]; tr=np.arange(0,te[0]-10)
        Xtr=build(kind,tr); ytr=fwd.values[tr]; ok=valid[tr]&np.isfinite(ytr)&np.isfinite(Xtr).all(axis=2)
        # asset fixed intercepts via dummies
        rows=np.where(ok); Xr=Xtr[ok]; D=np.zeros((len(Xr),A)); D[np.arange(len(Xr)),rows[1]]=1
        Z=np.hstack([Xr,D]); yv=ytr[ok]
        beta=np.linalg.lstsq(Z.T@Z+1e-6*np.eye(Z.shape[1]),Z.T@yv,rcond=None)[0]
        res=yv-Z@beta; s2=float(res.var())
        Xte=build(kind,te); okte=valid[te]&np.isfinite(Xte).all(axis=2)
        Dte=np.broadcast_to(np.eye(A),(len(te),A,A))
        P=Xte@beta[:Xte.shape[2]]+beta[Xte.shape[2]:][None,:]
        P=np.where(okte,P,np.nan)
        pred[kind][te]=np.exp(2*P+s2)   # variance forecast (daily variance)
def qlike(F,idx):
    y=fwd_r2.values[idx]; f=F[idx]; ok=np.isfinite(y)&np.isfinite(f)
    q=np.where(ok,y/f-np.log(y/f)-1,np.nan); return np.nanmean(q,axis=1)
test=np.where((dates.year>=2009))[0]
qh=qlike(pred['HAR'],test); qx=qlike(pred['HARX'],test)
okd=np.isfinite(qh)&np.isfinite(qx); d=pd.Series((qx-qh)[okd],index=dates[test][okd])
rng=np.random.default_rng(20)
def boot(x,B=4000,bl=21,sign=1):
    a=x.values;n=len(a);m=a-a.mean();o=[]
    for _ in range(B):
        idx=np.concatenate([np.arange(s,s+bl)%n for s in rng.integers(0,n,n//bl+1)])[:n];o.append(m[idx].mean())
    o=np.array(o); return float((o<=a.mean()).mean()) if sign<0 else float((o>=a.mean()).mean())
# OOS R2 of log vol
def r2(kind):
    P=0.5*np.log(pred[kind][test]); y=fwd.values[test]; ok=np.isfinite(P)&np.isfinite(y)&np.isfinite(f21.values[test])
    base=f21.values[test]
    return float(1-np.nansum((y-P)[ok]**2)/np.nansum((y-base)[ok]**2))
resA={'qlike_HAR':float(np.nanmean(qh)),'qlike_HARX':float(np.nanmean(qx)),'diff_HARX_minus_HAR':float(d.mean()),'boot_p_diff_ge0':boot(d,sign=-1),'oos_R2_vs_naive21_HAR':r2('HAR'),'oos_R2_vs_naive21_HARX':r2('HARX')}
# portfolios
cost_bps=np.array([5 if c in ('USO','DBC','GLD','SLV') else 2 for c in px.columns]); rr=r.fillna(0).values; availm=valid
naive=(r.rolling(21,min_periods=15).std()**2).values
def weights(sig2=None,unscaled=False):
    W=np.zeros((T,A)); cur=np.zeros(A)
    for t in range(T):
        if dates[t].year>=2009 and t%5==0:
            ok=availm[t]&(np.isfinite(sig2[t]) if sig2 is not None else True)
            n=ok.sum()
            if n>=6:
                w=np.zeros(A)
                if unscaled: w[ok]=1.0/n
                else: w[ok]=np.minimum(0.10/(np.sqrt(252*sig2[t][ok])),3.0)/n
                cur=w
        W[t]=cur
    return W
def port(W,mult=1.0):
    pos=np.vstack([np.zeros(A),W[:-1]]); dW=np.abs(np.diff(np.vstack([np.zeros(A),pos]),axis=0))
    gross=pos.sum(1); rfd=rf.values/252
    fin=np.where(gross<1,(1-gross)*rfd,-(gross-1)*(rfd+0.005/252))
    net=(pos*rr).sum(1)+fin-(dW*cost_bps*mult/1e4).sum(1)
    return pd.Series(net,index=dates)['2009-01-01':'2020-12-31']
def sh(x): return float(x.mean()/x.std()*np.sqrt(252))
def dd(x): c=(1+x).cumprod(); return float((c/c.cummax()-1).min())
def track(x): v=x.rolling(63).std()*np.sqrt(252); return float(np.sqrt(((v.dropna()-0.10)**2).mean()))
P={'unscaled':port(weights(unscaled=True)),'naive21':port(weights(naive)),'HAR':port(weights(pred['HAR'])),'HARX':port(weights(pred['HARX']))}
P2={'unscaled':port(weights(unscaled=True),2),'HARX':port(weights(pred['HARX']),2)}
resBC={k:{'sharpe':sh(v),'vol':float(v.std()*np.sqrt(252)),'ann_ret':float(v.mean()*252),'maxdd':dd(v),'vol_track_rmse_to_10pct':track(v)} for k,v in P.items()}
diff=P['HARX']-P['unscaled']; diff2=P2['HARX']-P2['unscaled']
resC={'sharpe_diff_HARX_minus_unscaled':sh(P['HARX'])-sh(P['unscaled']),'boot_p_diff':boot(diff),'sharpe_diff_2x':sh(P2['HARX'])-sh(P2['unscaled'])}
G={'A':resA['diff_HARX_minus_HAR']<0 and resA['boot_p_diff_ge0']<0.05,'B1':resBC['HARX']['vol_track_rmse_to_10pct']<=0.9*resBC['naive21']['vol_track_rmse_to_10pct'],'B2':resBC['HARX']['maxdd']>=resBC['unscaled']['maxdd'],'C1':resC['sharpe_diff_HARX_minus_unscaled']>=0.10 and resC['boot_p_diff']<0.05,'C2':resC['sharpe_diff_2x']>=0}
out={'prereg_sha':H,'A_forecast':resA,'B_C_portfolios':resBC,'C_profit':resC,'claims':{k:bool(v) for k,v in G.items()}}
print(json.dumps(out,indent=1)); json.dump(out,open('trader/ledger/res_v20.json','w'),indent=1)
# POST-HOC diagnostic (not preregistered; labelled): paired block bootstrap of the Sharpe DIFFERENCE, HARX-targeted minus unscaled and minus naive21
def sdiff_boot(a,b,B=4000,bl=21):
    rng=np.random.default_rng(21); n=len(a); av=a.values; bv=b.values; o=[]
    for _ in range(B):
        idx=np.concatenate([np.arange(s,s+bl)%n for s in rng.integers(0,n,n//bl+1)])[:n]
        x=av[idx]; y=bv[idx]; o.append(x.mean()/x.std()-y.mean()/y.std())
    o=np.array(o)*np.sqrt(252); obs=sh(a)-sh(b)
    return float(obs), float(np.mean(o-np.mean(o)>=obs))
post={'HARX_minus_unscaled':sdiff_boot(P['HARX'],P['unscaled']),'HARX_minus_naive21':sdiff_boot(P['HARX'],P['naive21']),'naive21_minus_unscaled':sdiff_boot(P['naive21'],P['unscaled'])}
print('POST-HOC (sharpe diff, one-sided p):',post)
out['post_hoc_sharpe_diff_bootstrap_not_preregistered']=post
json.dump(out,open('trader/ledger/res_v20.json','w'),indent=1)

# POST-HOC robustness (not preregistered): execute one extra day later (weights shifted another day)
def port_lag(W,extra=1):
    W2=np.vstack([np.zeros((extra,A)),W[:-extra]]); return port(W2)
PL={'unscaled':port_lag(weights(unscaled=True)),'naive21':port_lag(weights(naive)),'HARX':port_lag(weights(pred['HARX']))}
lagres={k:{'sharpe':sh(v),'maxdd':dd(v)} for k,v in PL.items()}
print('POST-HOC extra-lag:',lagres)
out['post_hoc_extra_day_execution_lag_not_preregistered']=lagres
json.dump(out,open('trader/ledger/res_v20.json','w'),indent=1)
