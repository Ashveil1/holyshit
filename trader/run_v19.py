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

class Enc(nn.Module):
    def __init__(s):
        super().__init__(); s.inp=nn.Linear(7,32); s.emb=nn.Embedding(A,32); s.memb=nn.Parameter(torch.zeros(32))
        s.enc=nn.TransformerEncoder(nn.TransformerEncoderLayer(32,4,64,0.2,batch_first=True),2)
        s.rec=nn.Linear(32,5); s.head=nn.Linear(32,1)
    def h(s,x,m,tok=None):
        z=s.inp(x)+s.emb.weight[None]
        if tok is not None: z=z+tok[...,None].float()*s.memb
        return s.enc(z,src_key_padding_mask=~m)
    def forward(s,x,m): return s.head(s.h(x,m)).squeeze(-1)
def pretrain(m,tr_idx,Xt,Vt,perm_dates=False):
    opt=torch.optim.AdamW([p for n,p in m.named_parameters() if not n.startswith('head')],1e-3,weight_decay=1e-3)
    n=len(tr_idx)
    if perm_dates:
        g=torch.Generator(device='cpu').manual_seed(7)
        Xp=Xt.clone()
        for a in range(A): Xp[:,a]=Xt[torch.randperm(n,generator=g).to(dev),a]
        Xt=Xp
    for ep in range(8):
        m.train(); perm=torch.randperm(n,device=dev)
        for i in range(0,n,64):
            b=perm[i:i+64]; v=Vt[b]; tok=(torch.rand(v.shape,device=dev)<0.25)&v
            if tok.sum()<2: continue
            x=Xt[b].clone(); x[tok]=0.0
            h=m.h(x,v,tok); rec=m.rec(h)
            loss=(((rec-Xt[b][...,:5])**2).mean(-1)*tok).sum()/tok.sum()
            opt.zero_grad(); loss.backward(); opt.step()
def train(tr_idx,pre,seed,shift=0,perm_dates=False):
    torch.manual_seed(seed); np.random.seed(seed)
    m=Enc().to(dev)
    Xt=torch.tensor(X[tr_idx],dtype=torch.float32,device=dev); Vt=torch.tensor(valid[tr_idx],device=dev)
    if pre: pretrain(m,tr_idx,Xt,Vt,perm_dates)
    for p in m.parameters(): p.requires_grad=False
    for p in m.head.parameters(): p.requires_grad=True
    ysrc=np.roll(yd,shift,axis=0) if shift else yd; msrc=np.roll(yv,shift,axis=0) if shift else yv
    Yt=torch.tensor(ysrc[tr_idx],dtype=torch.float32,device=dev); Mt=torch.tensor(msrc[tr_idx]&valid[tr_idx],device=dev)
    opt=torch.optim.AdamW(m.head.parameters(),1e-3,weight_decay=1e-3); n=len(tr_idx)
    for ep in range(12):
        m.eval(); perm=torch.randperm(n,device=dev)
        for i in range(0,n,64):
            b=perm[i:i+64]; mk=Mt[b]
            if mk.sum()<4: continue
            with torch.no_grad(): h=m.h(Xt[b],Vt[b])
            p=m.head(h).squeeze(-1)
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
def walk(pre,seeds,shift_fn=None,perm_dates=False):
    P=np.full((T,A),np.nan)
    for yr in years:
        te=np.where(dates.year==yr)[0]; first=te[0]
        tr=np.arange(0,first-10); tr=tr[(yd[tr]!=0).any(axis=1)&(valid[tr].sum(axis=1)>=6)]
        # drop last 5 train days whose targets look into purge zone already handled by -10
        ms=[train(tr,pre,s,shift_fn(yr,len(tr)) if shift_fn else 0,perm_dates) for s in seeds]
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
t0=time.time()
Ppre=walk(True,[0,1,2]); print('pre done',time.time()-t0,flush=True)
Prand=walk(False,[0,1,2]); print('rand done',time.time()-t0,flush=True)
nulls=[];nulls_pd=[]
for k in range(10):
    rng=np.random.default_rng(1900+k)
    nulls.append(sh(strat(walk(True,[200+k],lambda yr,n,rng=rng:int(rng.integers(60,max(61,n-60))))))); print('null_shift',k,nulls[-1],flush=True)
for k in range(10):
    nulls_pd.append(sh(strat(walk(True,[300+k],None,True)))); print('null_permdates',k,nulls_pd[-1],flush=True)
spre=strat(Ppre); srand=strat(Prand)
yrs=spre.groupby(spre.index.year).apply(lambda x:float((1+x).prod()-1))
ic=[]
for t in range(T):
    if dates[t].year>=2009 and np.isfinite(Ppre[t]).all() and yv[t].sum()>=12: ic.append(np.corrcoef(Ppre[t][yv[t]],yd[t][yv[t]])[0,1])
res={'P_pre':{'sharpe':{'1x':sh(spre),'2x':sh(strat(Ppre,2)),'3x':sh(strat(Ppre,3))},'ann_ret':float(spre.mean()*252),'vol':float(spre.std()*np.sqrt(252)),'boot_p':boot(spre),'years':{str(k):v for k,v in yrs.items()},'mean_ic':float(np.nanmean(ic))},
 'P_rand':{'sharpe':{'1x':sh(srand),'2x':sh(strat(Prand,2))},'boot_p':boot(srand)},'null_shift':nulls,'null_permdates':nulls_pd,'null_max':max(nulls+nulls_pd)}
G={'G1':res['P_pre']['sharpe']['1x']>=0.5,'G2':res['P_pre']['boot_p']<0.025,'G3':res['P_pre']['sharpe']['1x']>res['null_max'],'G4':res['P_pre']['sharpe']['1x']-res['P_rand']['sharpe']['1x']>=0.15,'G5':res['P_pre']['sharpe']['2x']>=0,'G6':sum(v>0 for v in yrs.values)>=8}
res['gates']={k:bool(v) for k,v in G.items()}; res['pass']=all(G.values()); res['device']=dev
print(json.dumps(res,indent=1)); json.dump(res,open('/kaggle/working/res_v19.json','w'),indent=1)
