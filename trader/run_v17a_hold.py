# funding/basis carry v17a dev run. prereg_v17a.json. AI-authored / not human-validated
import pandas as pd, numpy as np, json, hashlib
H=hashlib.sha256(open('trader/prereg_v17a.json','rb').read()).hexdigest()[:12]
S,E='2023-01-01','2026-10-31'
dt=pd.read_csv('/tmp/dtb3_full.csv',index_col=0,parse_dates=True)['DTB3'].replace('',np.nan).astype(float).ffill()
def load(sym):
    j=json.load(open(f'/tmp/hold/{sym}.json'))
    k=pd.DataFrame(j['k'],columns=['d','c','q']).drop_duplicates('d').set_index('d'); k.index=pd.to_datetime(k.index)
    f=pd.DataFrame(j['f'],columns=['d','r']); f['d']=pd.to_datetime(f['d'])
    fday=f.groupby('d')['r'].sum(); fcnt=f.groupby('d')['r'].count()
    sp=pd.read_csv(f'/tmp/hold/{sym}_spot.csv',index_col=0,parse_dates=True)['close']
    idx=k.index
    return pd.DataFrame({'perp':k['c'],'spot':sp.reindex(idx),'fund':fday.reindex(idx).fillna(0)}), f
rf=(dt.reindex(pd.date_range('2022-12-01','2026-10-31')).ffill()/100)
def asset(sym):
    d,f=load(sym)
    fa=f.set_index('d')['r']; prints=fa.rolling(21,min_periods=21).mean()*3*365
    F=prints.groupby(level=0).last().reindex(d.index).ffill()
    carry_ret=d['fund']+d['spot'].pct_change()-d['perp'].pct_change()
    on=(F>(rf.reindex(d.index)+0.03)).shift(1).fillna(False)
    return on,carry_ret
def run(mult=1.0,shift=0):
    ons=[];rets=[]
    for s in ['BTCUSDT','ETHUSDT']:
        on,cr=asset(s)
        if shift: on=pd.Series(np.roll(on.values,shift),index=on.index)
        ons.append(on); rets.append(cr)
    idx=ons[0].index; r_d=rf.reindex(idx)/365
    tot=0
    for on,cr in zip(ons,rets):
        toggles=on.astype(int).diff().abs().fillna(0)
        asset_ret=(cr/1.25).where(on,0)-toggles*15*mult/1e4/1.25
        tot=tot+asset_ret/2
    off_frac=1-sum(o.astype(float) for o in ons)/2
    ret=tot+r_d*off_frac
    return (ret-r_d)[S:E], sum(o.astype(float) for o in ons)[S:E]/2
def sh(x): return x.mean()/x.std()*np.sqrt(365) if x.std()>0 else 0.0
rng=np.random.default_rng(171)
n1,onfrac=run(); n2,_=run(2); n3,_=run(3)
def boot(x,B=4000,bl=21):
    a=x.values;n=len(a);m=a-a.mean();o=[]
    for _ in range(B):
        idx=np.concatenate([np.arange(s,s+bl)%n for s in rng.integers(0,n,n//bl+1)])[:n];o.append(m[idx].mean())
    return float((np.array(o)>=a.mean()).mean())
null=[sh(run(1,int(rng.integers(30,1000)))[0]) for _ in range(200)]
cum=(1+n1).cumprod(); dd=float((cum/cum.cummax()-1).min())
yrs={str(y):float((1+n1[str(y)]).prod()-1) for y in range(2023,2027)}
res={'prereg_sha':H,'sharpe':{'1x':sh(n1),'2x':sh(n2),'3x':sh(n3)},'ann_excess':float(n1.mean()*365),'vol':float(n1.std()*np.sqrt(365)),'maxdd':dd,'boot_p':boot(n1),'null_p975':float(np.percentile(null,97.5)),'years_excess':yrs,'on_fraction':float(onfrac.mean())}
G0={'C1':res['sharpe']['1x']>=0.5,'C2':res['boot_p']<0.05,'C3':res['sharpe']['1x']>res['null_p975'],'C4':res['sharpe']['2x']>=0,'C5':sum(v>0 for v in yrs.values())>=2,'C6':dd>=-0.10}
res['holdout_gate']={'sharpe_gt0':bool(res['sharpe']['1x']>0),'boot_p_lt_0.05':bool(res['boot_p']<0.05),'positive_excess':bool(res['ann_excess']>0)};res['pass']=all(res['holdout_gate'].values())
print(json.dumps(res,indent=1));json.dump(res,open('trader/ledger/res_v17a_holdout.json','w'),indent=1)
