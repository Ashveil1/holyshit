"""v13b: frozen v13 signals on FRED-built instruments, 1988-2020. DEV only. AI-authored / not human-validated.
usage: python3 trader/run_v13b.py FRED_DIR OUT_JSON"""
import sys, os, json, hashlib, math
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(__file__)); import run_v13 as R
d, out = sys.argv[1:3]
def ld(s):
    x = pd.read_csv(os.path.join(d, s + ".csv"), na_values=["."]).set_index("observation_date"); x.index = pd.to_datetime(x.index); return x.iloc[:, 0].astype(float)
SLB = {"equity": ["NASDAQCOM"], "bond": ["DGS2", "DGS5", "DGS10", "DGS30"], "commodity": ["DCOILWTICO", "DCOILBRENTEU", "DHHNGSP"], "fx": ["DEXJPUS", "DEXUSEU", "DEXUSUK", "DEXCAUS", "DEXSZUS", "DEXUSAL", "DEXNOUS", "DEXSDUS"]}
INV = {"DEXJPUS", "DEXCAUS", "DEXSZUS", "DEXNOUS", "DEXSDUS"}; MAT = {"DGS2": 2, "DGS5": 5, "DGS10": 10, "DGS30": 30}
raw = {s: ld(s) for sl in SLB.values() for s in sl}; rf0 = ld("DTB3")
idx = pd.bdate_range("1986-01-01", R.EV1)
rf = (rf0.reindex(idx).ffill().bfill() / 100 / 252)
# build a price-like index per instrument whose pct_change equals the stated return (before the rf subtraction in R.build)
P = pd.DataFrame(index=idx)
for s, x in raw.items():
    x = x.reindex(idx)
    if s in MAT:
        y = x.ffill() / 100; M = MAT[s]; D = (1 - (1 + y / 2) ** (-2 * M)) / y
        r = y.shift(1) / 252 - D * (y - y.shift(1)) ; r = r.where(x.notna() & x.shift(1).notna() | True)
        P[s] = (1 + r.fillna(0)).cumprod()                       # rf subtracted later by build
    elif s in ("DCOILWTICO", "DCOILBRENTEU", "DHHNGSP", "NASDAQCOM"):
        xv = x.where(x > 0); P[s] = xv.ffill(limit=5)
        P[s] = P[s].where(xv.notna() | xv.ffill(limit=5).notna())
    else:
        v = x.ffill(limit=5); P[s] = 1 / v if s in INV else v
P = P[P.index <= R.EV1]
R.SL = SLB; R.COMM = set(SLB["commodity"]); R.EV0 = "1988-01-01"; R.NORF = set(SLB["fx"])
pre = hashlib.sha256(open(os.path.join(os.path.dirname(__file__), "prereg_v13b.json"), "rb").read()).hexdigest()
print("prereg", pre[:12], "instruments", P.shape, "first valid", {c: str(P[c].first_valid_index())[:10] for c in P.columns}, flush=True)
O = {"prereg_sha256": pre}
for k in ("S1", "S2"):
    r = R.run_one(P, rf, k, N=113); O[k] = r
    sig = R.signals(P, k); net = R.build(P, rf, sig, list(SLB))[0]
    for a, b in (("1988-01-01", "2000-12-31"), ("2001-01-01", "2020-12-31")):
        x = net[(net.index >= a) & (net.index <= b)]; r["sharpe_" + a[:4] + "_" + b[:4]] = R.sharpe(x)
    print(k, "sharpe 1x/2x/3x %.2f %.2f %.2f gross %.2f ann_ret %.1f%% vol %.1f%% dd %.0f%% turn/yr %.0f boot_p %.4f null p97.5 %.2f long-only %.2f alpha %.1f%% beta %.2f ex0809 %.2f" % (r["sharpe_x1"], r["sharpe_x2"], r["sharpe_x3"], r["gross_sharpe"], r["ann_ret"] * 100, r["ann_vol"] * 100, r["maxdd"] * 100, r["turnover_per_year"], r["boot_p"], r["null_shift"]["p97.5"], r["long_only_sharpe"], r["alpha_ann"] * 100, r["beta_to_long"], r["sharpe_ex_2008_09"]), flush=True)
    print(k, "subperiod 1988-2000 %.2f, 2001-2020 %.2f" % (r["sharpe_1988_2000"], r["sharpe_2001_2020"]), "sleeves", {a: round(b, 2) for a, b in r["sleeve_sharpe_x1"].items()}, "gates", {a: bool(b) for a, b in r["gates"].items()}, "passed", r["gates_passed"], "/7 dev_pass", r["dev_pass"], flush=True)
json.dump(O, open(out, "w"), indent=1, default=float)
