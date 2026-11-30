# v18 cross-asset attention vs per-asset MLP, exploratory. prereg_v18.json. AI-authored / not human-validated
import numpy as np, pandas as pd, torch, torch.nn as nn, json, hashlib, glob, sys, time
dev='cuda' if torch.cuda.is_available() else 'cpu'
f=glob.glob('/kaggle/input/**/etf_dev_adjclose.csv',recursive=True)[0]
print('sha',hashlib.sha256(open(f,'rb').read()).hexdigest()[:16],flush=True)
px=pd.read_csv(f,index_col=0,parse_dates=True).sort_index()
px=px.loc[:'2020-12-31']; A=px.shape[1]; T=len(px)
r=px.pct_change(fill_method=None)
vol=r.rolling(60,min_periods=40).std()
def vn(x): return x/(vol*np.sqrt(1))  # per-day vol normalization
F=[]
for n in (1,5,21,63):
    F.append((px/px.shift(n)-1)/(vol*np.sqrt(n)))
rv=r.rolling(21,min_periods=15).std(); F.append(rv/rv.rolling(252,min_periods=120).mean()-1)
mkt5=F[1].mean(axis=1); mkt21=F[2].mean(axis=1)
F.append(pd.DataFrame(np.tile(mkt5.values[:,None],(1,A)),index=px.index,columns=px.columns))
F.append(pd.DataFrame(np.tile(mkt21.values[:,None],(1,A)),index=px.index,columns=px.columns))
X=np.stack([x.values for x in F],axis=2)                       # T,A,6
hist=px.notna().cumsum().values
valid=(hist>=252)&np.isfinite(X).all(axis=2)
X=np.nan_to_num(np.clip(X,-6,6))
y=(px.shift(-5)/px-1)/(vol*np.sqrt(5)); y=y.values
yv=np.isfinite(y)&valid
yd=np.where(yv,y,np.nan); yd=yd-np.nanmean(yd,axis=1,keepdims=True); yd=np.nan_to_num(np.clip(yd,-5,5))
class Rel(nn.Module):
    def __init__(s,rel=True):
        super().__init__(); s.rel=rel; s.inp=nn.Linear(6,32); s.emb=nn.Embedding(A,32)
        if rel: s.enc=nn.TransformerEncoder(nn.TransformerEncoderLayer(32,4,64,0.2,batch_first=True),2)
        else: s.mlp=nn.Sequential(nn.Linear(32,32),nn.ReLU(),nn.Dropout(0.2),nn.Linear(32,32),nn.ReLU())
        s.head=nn.Linear(32,1)
    def forward(s,x,m):
        h=s.inp(x)+s.emb.weight[None]
        h=s.enc(h,src_key_padding_mask=~m) if s.rel else s.mlp(h)
        return s.head(h).squeeze(-1)
def train(tr_idx,rel,seed,shift=0):
    torch.manual_seed(seed); np.random.seed(seed)
    m=Rel(rel).to(dev); opt=torch.optim.AdamW(m.parameters(),1e-3,weight_decay=1e-3)
    Xt=torch.tensor(X[tr_idx],dtype=torch.float32,device=dev); Mt=torch.tensor(yv[tr_idx]&valid[tr_idx],device=dev)
    ysrc=np.roll(yd,shift,axis=0) if shift else yd
    msrc=np.roll(yv,shift,axis=0) if shift else yv
    Yt=torch.tensor(ysrc[tr_idx],dtype=torch.float32,device=dev); Mt=torch.tensor(msrc[tr_idx]&valid[tr_idx],device=dev)
    Vt=torch.tensor(valid[tr_idx],device=dev); n=len(tr_idx)
    for ep in range(12):
        m.train(); perm=torch.randperm(n,device=dev)
        for i in range(0,n,64):
            b=perm[i:i+64]; mk=Mt[b]
            if mk.sum()<4: continue
            p=m(Xt[b],Vt[b])
            loss=(((p-Yt[b])**2)*mk).sum()/mk.sum()
            opt.zero_grad(); loss.backward(); opt.step()
    return m
def predict(models,idx):
    out=np.zeros((len(idx),A))
    Xt=torch.tensor(X[idx],dtype=torch.float32,device=dev); ones=torch.tensor(valid[idx]|(valid[idx].sum(1,keepdims=True)==0),device=dev)
    with torch.no_grad():
        for m in models:
            m.eval(); out+=m(Xt,ones).cpu().numpy()
    return out/len(models)
dates=px.index; years=list(range(2009,2021))
def walk(rel,seeds,shift_fn=None):
    P=np.full((T,A),np.nan)
    for yr in years:
        te=np.where(dates.year==yr)[0]; first=te[0]
        tr=np.arange(0,first-10); tr=tr[(yd[tr]!=0).any(axis=1)&(valid[tr].sum(axis=1)>=6)]
        # drop last 5 train days whose targets look into purge zone already handled by -10
        ms=[train(tr,rel,s,shift_fn(yr,len(tr)) if shift_fn else 0) for s in seeds]
        P[te]=predict(ms,te)
    return P
cost_bps=np.array([5 if c in ('USO','DBC','GLD','SLV') else 2 for c in px.columns])
rr=r.fillna(0).values
def strat(P,mult=1.0):
    W=np.zeros((T,A))
    for t in range(0,T,1):
        pass
    reb=[t for t in range(T) if dates[t].year>=2009 and (t%5==0)]
    cur=np.zeros(A); Wd=np.zeros((T,A)); last=0
    ptr=0
    for t in range(T):
        if t in set(reb[:0]): pass
    rebset=set(reb)
    for t in range(T):
        if t in rebset:
            ok=valid[t]&np.isfinite(P[t])
            idx=np.where(ok)[0]
            if len(idx)>=12:
                o=idx[np.argsort(P[t,idx])]; w=np.zeros(A); w[o[-5:]]=0.1; w[o[:5]]=-0.1; cur=w
        Wd[t]=cur
    pos=np.vstack([np.zeros(A),Wd[:-1]])
    dW=np.abs(np.diff(np.vstack([np.zeros(A),pos]),axis=0))
    net=(pos*rr).sum(1)-(dW*cost_bps*mult/1e4).sum(1)-(-np.minimum(pos,0)).sum(1)*0.005*mult/252
    s=pd.Series(net,index=dates); return s['2009-01-01':'2020-12-31']
def sh(x): return float(x.mean()/x.std()*np.sqrt(252))
def boot(x,B=4000,bl=21,seed=18):
    rng=np.random.default_rng(seed); a=x.values; n=len(a); mm=a-a.mean(); o=[]
    for _ in range(B):
        idx=np.concatenate([np.arange(s,s+bl)%n for s in rng.integers(0,n,n//bl+1)])[:n]; o.append(mm[idx].mean())
    return float((np.array(o)>=a.mean()).mean())
t0=time.time(); res={}
Prel=walk(True,[0,1,2]); print('rel done',time.time()-t0,flush=True)
Pind=walk(False,[0,1,2]); print('ind done',time.time()-t0,flush=True)
nulls=[]
for k in range(10):
    rng=np.random.default_rng(1800+k)
    Pn=walk(True,[100+k],lambda yr,n,rng=rng:int(rng.integers(60,max(61,n-60))))
    nulls.append(sh(strat(Pn))); print('null',k,nulls[-1],flush=True)
srel=strat(Prel); sind=strat(Pind)
yrs=srel.groupby(srel.index.year).apply(lambda x:float((1+x).prod()-1))
res={'M_rel':{'sharpe':{'1x':sh(srel),'2x':sh(strat(Prel,2)),'3x':sh(strat(Prel,3))},'ann_ret':float(srel.mean()*252),'vol':float(srel.std()*np.sqrt(252)),'boot_p':boot(srel),'years':{str(k):v for k,v in yrs.items()}},
 'M_ind':{'sharpe':{'1x':sh(sind),'2x':sh(strat(Pind,2))},'boot_p':boot(sind)},'null_sharpes':nulls,'null_max':max(nulls)}
# raw predictive correlation for context
ic=[]
for t in range(T):
    if dates[t].year>=2009 and np.isfinite(Prel[t]).all():
        ok=yv[t]
        if ok.sum()>=12: ic.append(np.corrcoef(Prel[t][ok],yd[t][ok])[0,1])
res['M_rel']['mean_ic']=float(np.nanmean(ic))
G={'G1':res['M_rel']['sharpe']['1x']>=0.5,'G2':res['M_rel']['boot_p']<0.025,'G3':res['M_rel']['sharpe']['1x']>res['null_max'],'G4':res['M_rel']['sharpe']['1x']-res['M_ind']['sharpe']['1x']>=0.15,'G5':res['M_rel']['sharpe']['2x']>=0,'G6':sum(v>0 for v in yrs.values)>=8}
res['gates']={k:bool(v) for k,v in G.items()}; res['pass']=all(G.values()); res['device']=dev
print(json.dumps(res,indent=1)); json.dump(res,open('/kaggle/working/res_v18.json','w'),indent=1)
