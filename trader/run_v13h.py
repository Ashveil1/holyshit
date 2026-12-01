"""v13h: ONE-SHOT holdout for frozen S2 (2021-01-01..2026-11), ETF primary, FRED secondary. AI-authored / not human-validated.
usage: python3 trader/run_v13h.py ETF_FULL_CSV FRED_DIR DTB3_FULL_CSV OUT_JSON"""
import sys, os, json, hashlib, math
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(__file__)); import run_v13 as R
etf, fd, dtb, out = sys.argv[1:5]
H0 = "2021-01-01"
def ev_(x, a, b): return x[(x.index >= a) & (x.index <= b)]
def report(name, P, rf, sl, end, norf=()):
    R.SL = sl; R.COMM = set(sl.get("commodity", [])); R.NORF = set(norf); R.EV0, R.EV1 = H0, end
    allsl = list(sl); sig = R.signals(P, "S2"); r = {"scored": [H0, end]}
    nets = {}
    for m in (1, 2, 3):
        net, gross, to = R.build(P, rf, sig, allsl, mult=m); nets[m] = ev_(net, H0, end); r["sharpe_x%d" % m] = R.sharpe(nets[m])
        if m == 1: g = ev_(gross, H0, end); r["gross_sharpe"] = R.sharpe(g); r["turnover_per_year"] = float(ev_(to, H0, end).sum() / (len(g) / 252)); r["ann_ret"] = float(nets[1].mean() * 252); r["ann_vol"] = float(nets[1].std() * math.sqrt(252)); eq = (1 + nets[1]).cumprod(); r["maxdd"] = float((eq / eq.cummax() - 1).min()); r["n_days"] = int(len(g)); r["cum_net_pct"] = float((eq.iloc[-1] - 1) * 100)
    r["boot_p"] = R.boot_p(nets[1])
    lo = ev_(R.build(P, rf, R.signals(P, "LONG"), allsl)[0], H0, end); r["long_only_sharpe"] = R.sharpe(lo)
    a = pd.concat([nets[1], lo], axis=1).dropna(); b = np.polyfit(a.iloc[:, 1], a.iloc[:, 0], 1); r["beta_to_long"] = float(b[0]); r["alpha_ann"] = float(b[1] * 252)
    yrs = nets[1].groupby(nets[1].index.year).sum(); r["yearly_net_pct"] = {int(k): round(float(v) * 100, 1) for k, v in yrs.items()}
    rng = np.random.RandomState(11); nl = []; L = len(P)
    for _ in range(200):
        sh = {c: int(rng.randint(252, L - 252)) for c in P.columns}; nl.append(R.sharpe(ev_(R.build(P, rf, sig, allsl, shift=sh)[0], H0, end)))
    nl.sort(); r["null_shift"] = {"p50": nl[100], "p97.5": nl[195]}
    r["H"] = {"H1": bool(r["sharpe_x1"] > 0 and r["boot_p"] < 0.05), "H2": bool(r["sharpe_x1"] > r["long_only_sharpe"]), "H3": bool(r["alpha_ann"] > 0), "H4": bool(r["sharpe_x2"] >= 0)}
    r["confirmed"] = bool(all(r["H"].values()))
    r["money_per_year_usd_at_observed_vol"] = {str(k): round(k * r["ann_ret"], 0) for k in (1000, 10000, 100000)}
    print(name, "sharpe 1x/2x/3x %.2f %.2f %.2f gross %.2f | ann_ret %.2f%% vol %.2f%% dd %.1f%% cum %.1f%% turn/yr %.0f | boot_p %.4f | long-only %.2f alpha %.2f%% beta %.2f | null p97.5 %.2f" % (r["sharpe_x1"], r["sharpe_x2"], r["sharpe_x3"], r["gross_sharpe"], r["ann_ret"] * 100, r["ann_vol"] * 100, r["maxdd"] * 100, r["cum_net_pct"], r["turnover_per_year"], r["boot_p"], r["long_only_sharpe"], r["alpha_ann"] * 100, r["beta_to_long"], r["null_shift"]["p97.5"]), flush=True)
    print(name, "H", r["H"], "confirmed", r["confirmed"], "yearly", r["yearly_net_pct"], flush=True); return r
pre = hashlib.sha256(open(os.path.join(os.path.dirname(__file__), "prereg_v13h.json"), "rb").read()).hexdigest()
O = {"prereg_sha256": pre, "etf_full_sha256": hashlib.sha256(open(etf, "rb").read()).hexdigest()}; print("prereg", pre[:12], flush=True)
# ETF (primary)
P = pd.read_csv(etf, index_col=0, parse_dates=True).sort_index(); P = P[P.index <= "2026-11-27"]
rf = pd.read_csv(dtb, parse_dates=["observation_date"], na_values=["."]).set_index("observation_date")["DTB3"].reindex(P.index, method="ffill").ffill().bfill() / 100 / 252
O["ETF_primary"] = report("ETF(primary)", P, rf, R.SL, "2026-11-27")
# FRED (secondary): identical construction to run_v13b
SLB = {"equity": ["NASDAQCOM"], "bond": ["DGS2", "DGS5", "DGS10", "DGS30"], "commodity": ["DCOILWTICO", "DCOILBRENTEU", "DHHNGSP"], "fx": ["DEXJPUS", "DEXUSEU", "DEXUSUK", "DEXCAUS", "DEXSZUS", "DEXUSAL", "DEXNOUS", "DEXSDUS"]}
INV = {"DEXJPUS", "DEXCAUS", "DEXSZUS", "DEXNOUS", "DEXSDUS"}; MAT = {"DGS2": 2, "DGS5": 5, "DGS10": 10, "DGS30": 30}
def ld(s):
    x = pd.read_csv(os.path.join(fd, s + ".csv"), na_values=["."]).set_index("observation_date"); x.index = pd.to_datetime(x.index); return x.iloc[:, 0].astype(float)
idx = pd.bdate_range("1986-01-01", "2026-11-20"); rf2 = pd.read_csv(dtb, parse_dates=["observation_date"], na_values=["."]).set_index("observation_date")["DTB3"].reindex(idx, method="ffill").ffill().bfill() / 100 / 252
Q = pd.DataFrame(index=idx)
for sl in SLB.values():
    for s in sl:
        x = ld(s).reindex(idx)
        if s in MAT:
            y = x.ffill() / 100; M = MAT[s]; D = (1 - (1 + y / 2) ** (-2 * M)) / y; r_ = y.shift(1) / 252 - D * (y - y.shift(1)); Q[s] = (1 + r_.fillna(0)).cumprod()
        elif s in ("DCOILWTICO", "DCOILBRENTEU", "DHHNGSP", "NASDAQCOM"):
            xv = x.where(x > 0); Q[s] = xv.ffill(limit=5); Q[s] = Q[s].where(xv.notna() | xv.ffill(limit=5).notna())
        else:
            v = x.ffill(limit=5); Q[s] = 1 / v if s in INV else v
O["FRED_secondary"] = report("FRED(secondary)", Q, rf2, SLB, "2026-11-20", norf=SLB["fx"])
json.dump(O, open(out, "w"), indent=1, default=float)
