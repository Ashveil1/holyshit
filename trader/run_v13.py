"""v13: ETF time-series trend (S1 12-1, S2 1/3/12m avg), weekly, risk-scaled, class-budgeted. DEV only (<=2020-12-31). AI-authored / not human-validated.
usage: python3 trader/run_v13.py ETF_CSV DTB3_CSV OUT_JSON"""
import sys, json, hashlib, os, math
import numpy as np, pandas as pd
from statistics import NormalDist
SL = {"equity": ["SPY","QQQ","IWM","EFA","EEM","EWJ","VNQ","XLE","XLF","XLK","XLV","XLU","XLP","XLY","XLI","XLB"], "bond": ["TLT","IEF","SHY","LQD","TIP","AGG"], "commodity": ["GLD","SLV","USO","DBC"], "fx": ["UUP","FXE","FXY","FXB","FXA","FXC"]}
COMM = set(SL["commodity"]); EV0, EV1 = "2001-01-01", "2020-12-31"; NORF = set(); COSTBPS = {}; SHORTFEE = 50

def load(etf, dtb):
    P = pd.read_csv(etf, index_col=0, parse_dates=True).sort_index(); P = P[P.index <= EV1]
    rf = pd.read_csv(dtb, parse_dates=["date"]).set_index("date")["dtb3"].reindex(P.index, method="ffill").ffill().bfill() / 100 / 252
    return P, rf

def signals(P, kind):
    def mom(a, b): return np.sign(P.shift(a) / P.shift(b) - 1)
    if kind == "S1": s = mom(21, 252)
    elif kind == "S2": s = (mom(0, 21) + mom(0, 63) + mom(0, 252)) / 3
    elif kind == "LONG": s = pd.DataFrame(1.0, index=P.index, columns=P.columns)
    return s

def build(P, rf, sig, sleeves, mult=1.0, shift=None):
    R = P.pct_change(); X = R.sub(rf, axis=0)
    for c in NORF & set(X.columns): X[c] = R[c]
    nobs = P.notna().cumsum(); active = (nobs >= 273)
    sd = (X.rolling(60, min_periods=40).std() * math.sqrt(252)).clip(lower=0.02)
    s = sig.copy()
    if shift is not None:
        for c in s.columns:
            s[c] = np.roll(s[c].values, shift[c])
    s = s.where(active)
    cols = [c for sl in sleeves for c in SL[sl]]; cols = [c for c in cols if c in P.columns]
    W = pd.DataFrame(0.0, index=P.index, columns=cols)
    nsl = sum(((active[[c for c in SL[sl] if c in P.columns]].sum(axis=1)) > 0).astype(float) for sl in sleeves).replace(0, np.nan)
    for sl in sleeves:
        cs = [c for c in SL[sl] if c in P.columns]; na = active[cs].sum(axis=1).replace(0, np.nan)
        for c in cs: W[c] = (s[c] * (0.10 / sd[c]) / nsl / na).clip(-3, 3).fillna(0.0)
    upd = np.zeros(len(P), bool); upd[::5] = True
    W = W.where(pd.Series(upd, index=P.index), np.nan).ffill().fillna(0.0)
    pos = W.shift(1).fillna(0.0)                    # w[t] applies to return of t+1: shift so pos[t+1]=w[t]
    gross = (pos * X[cols].fillna(0.0)).sum(axis=1)
    dW = pos.diff().abs().fillna(0.0)
    bps = pd.Series({c: COSTBPS.get(c, (5 if c in COMM else 2)) for c in cols})
    cost = (dW * bps / 1e4).sum(axis=1) + (-pos.clip(upper=0)).sum(axis=1) * SHORTFEE / 1e4 / 252
    net = gross - cost * mult
    return net, gross, dW.sum(axis=1)

def ev(x): return x[(x.index >= EV0) & (x.index <= EV1)]
def sharpe(x): x = x.dropna(); return float(x.mean() / x.std() * math.sqrt(252)) if x.std() > 0 else 0.0

def boot_p(x, reps=4000, blk=21, seed=7):
    x = x.dropna().values; n = len(x); m = x.mean(); xc = x - m; rng = np.random.RandomState(seed); nb = n // blk + 1; cnt = 0
    for _ in range(reps):
        st = rng.randint(0, n - blk, nb); idx = (st[:, None] + np.arange(blk)).ravel()[:n]; cnt += xc[idx].mean() >= m
    return (cnt + 1) / (reps + 1)

def dsr_info(x, N, years):
    nd = NormalDist(); g = 0.5772156649; sr = sharpe(x); sd = 1 / math.sqrt(years)
    sr0 = sd * ((1 - g) * nd.inv_cdf(1 - 1 / N) + g * nd.inv_cdf(1 - 1 / (N * math.e)))
    return {"sharpe": sr, "expected_max_sharpe_under_null_N": sr0, "excess": sr - sr0, "approx_p_vs_null_max": 1 - nd.cdf((sr - sr0) / sd)}

def run_one(P, rf, kind, N=111):
    sig = signals(P, kind); allsl = list(SL)
    res = {"kind": kind}
    nets = {}
    for m in (1, 2, 3):
        net, gross, to = build(P, rf, sig, allsl, mult=m); nets[m] = ev(net)
        res["sharpe_x%d" % m] = sharpe(nets[m])
        if m == 1: res["gross_sharpe"] = sharpe(ev(gross)); res["turnover_per_year"] = float(ev(to).sum() / (len(ev(to)) / 252)); res["ann_ret"] = float(nets[1].mean() * 252); res["ann_vol"] = float(nets[1].std() * math.sqrt(252)); res["maxdd"] = float(((1 + nets[1]).cumprod() / (1 + nets[1]).cumprod().cummax() - 1).min())
    n1 = nets[1]; res["boot_p"] = boot_p(n1)
    yrs = n1.groupby(n1.index.year).sum(); res["yearly_net_pct"] = {int(k): round(float(v) * 100, 1) for k, v in yrs.items()}
    # circular shift null
    rng = np.random.RandomState(11); nl = []
    L = len(P)
    for r in range(200):
        sh = {c: int(rng.randint(252, L - 252)) for c in P.columns}
        net, _, _ = build(P, rf, sig, allsl, shift=sh); nl.append(sharpe(ev(net)))
    nl.sort(); res["null_shift"] = {"p50": nl[100], "p97.5": nl[195], "max": nl[-1]}
    # sleeves alone
    res["sleeve_sharpe_x1"] = {sl: sharpe(ev(build(P, rf, sig, [sl])[0])) for sl in allsl}
    ex = n1[~n1.index.year.isin([2008, 2009])]; res["sharpe_ex_2008_09"] = sharpe(ex)
    lo = ev(build(P, rf, signals(P, "LONG"), allsl)[0]); res["long_only_sharpe"] = sharpe(lo)
    a = pd.concat([n1, lo], axis=1).dropna(); b = np.polyfit(a.iloc[:, 1], a.iloc[:, 0], 1); res["beta_to_long"] = float(b[0]); res["alpha_ann"] = float(b[1] * 252)
    res["dsr_info"] = dsr_info(n1, N, len(n1) / 252)
    g = {"G1": res["sharpe_x1"] >= 0.40, "G2": res["boot_p"] < 0.0125, "G3": res["sharpe_x1"] > res["null_shift"]["p97.5"], "G4": res["sharpe_x2"] >= 0,
         "G5": sum(v > 0 for v in res["sleeve_sharpe_x1"].values()) >= 3, "G6": res["sharpe_ex_2008_09"] > 0, "G7": res["alpha_ann"] > 0}
    res["gates"] = g; res["gates_passed"] = int(sum(g.values())); res["dev_pass"] = bool(all(g.values()))
    return res

if __name__ == "__main__":
    etf, dtb, out = sys.argv[1:4]
    P, rf = load(etf, dtb); pre = hashlib.sha256(open(os.path.join(os.path.dirname(__file__), "prereg_v13.json"), "rb").read()).hexdigest()
    print("prereg", pre[:12], "assets", P.shape, flush=True)
    R = {"prereg_sha256": pre, "etf_sha256": hashlib.sha256(open(etf, "rb").read()).hexdigest()}
    for k in ("S1", "S2"):
        r = run_one(P, rf, k); R[k] = r
        print(k, "sharpe 1x/2x/3x %.2f %.2f %.2f gross %.2f ann_ret %.1f%% vol %.1f%% dd %.0f%% turn/yr %.0f boot_p %.4f null p97.5 %.2f long-only %.2f alpha %.1f%% beta %.2f ex0809 %.2f" % (r["sharpe_x1"], r["sharpe_x2"], r["sharpe_x3"], r["gross_sharpe"], r["ann_ret"] * 100, r["ann_vol"] * 100, r["maxdd"] * 100, r["turnover_per_year"], r["boot_p"], r["null_shift"]["p97.5"], r["long_only_sharpe"], r["alpha_ann"] * 100, r["beta_to_long"], r["sharpe_ex_2008_09"]), flush=True)
        print(k, "sleeves", {a: round(b, 2) for a, b in r["sleeve_sharpe_x1"].items()}, "gates", r["gates"], "passed", r["gates_passed"], "/7", "dev_pass", r["dev_pass"], flush=True)
        print(k, "DSR info", {a: round(b, 3) for a, b in r["dsr_info"].items()}, flush=True)
    json.dump(R, open(out, "w"), indent=1, default=float)
