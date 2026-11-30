"""Pre-registered v10 (4h, 15-min sampling, LightGBM only): learned models (logistic, LightGBM) with triple-barrier labels. DEV only. AI-authored / not human-validated."""
import sys, os, json, hashlib, random, math
import numpy as np
sys.path.insert(0, os.path.dirname(__file__))
import bt, ingest
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
import lightgbm as lgb

K_ATR, HOR, STEP, WARM, PURGE = 3, 48, 3, 200, 74

def atr_arr(B):
    n = len(B); a = np.zeros(n); tr0 = None; prev_c = B[0][4]; s = 0.0
    for i in range(n):
        _, o, h, l, c = B[i]
        tr = max(h - l, abs(h - prev_c), abs(l - prev_c)); prev_c = c
        if i < 14: s += tr; a[i] = s / (i + 1)
        else: a[i] = (a[i - 1] * 13 + tr) / 14
    return a

def features(B, atr):
    A = np.array(B, dtype=float); t, o, h, l, c = A[:, 0], A[:, 1], A[:, 2], A[:, 3], A[:, 4]
    n = len(B); idx = np.arange(WARM, n - HOR - 3, STEP)
    a = atr[idx]; cols = []
    for k in (1, 3, 6, 12, 24, 48): cols.append((c[idx] - c[idx - k]) / a)
    rng = h - l
    cols.append(rng[idx] / a)
    cols.append(np.array([rng[i - 11:i + 1].mean() for i in idx]) / a)
    cols.append((h[idx] - np.maximum(o[idx], c[idx])) / a); cols.append((np.minimum(o[idx], c[idx]) - l[idx]) / a); cols.append(np.abs(c[idx] - o[idx]) / a)
    a100 = np.array([atr[i - 100:i + 1].mean() for i in idx]); cols.append(a / a100)
    hr = ((t[idx] % 86400) / 3600.0); cols.append(np.sin(2 * math.pi * hr / 24)); cols.append(np.cos(2 * math.pi * hr / 24)); cols.append(((t[idx] // 86400 + 4) % 7).astype(float))
    hi48 = np.array([h[i - 48:i].max() for i in idx]); lo48 = np.array([l[i - 48:i].min() for i in idx])
    cols.append((c[idx] - hi48) / a); cols.append((c[idx] - lo48) / a)
    hi12 = np.array([h[i - 12:i].max() for i in idx]); lo12 = np.array([l[i - 12:i].min() for i in idx])
    cols.append((c[idx] > hi12).astype(float)); cols.append((c[idx] < lo12).astype(float))
    return idx, np.vstack(cols).T, (c[idx] - c[idx - 12])

class Pick:
    """Signals only at chosen decision bars: dict i -> direction."""
    def __init__(s, dec, B, atr): s.dec, s.B, s.atr = dec, B, atr
    def on_bar(s, v, i):
        d = s.dec.get(i)
        if d is None: return None
        c = v.at(i)[4]
        return (d, c - d * int(K_ATR * s.atr[i]), 10)

def run_trades(B, atr, dec, costs, lo, hi):
    return bt.simulate(B, Pick(dec, B, atr), costs, max_hold=HOR, start=lo, end=hi)

def labels(B, atr, idx):
    y = np.zeros((len(idx), 2)); ok = np.zeros((len(idx), 2), bool)
    for j, i in enumerate(idx):
        for k, d in enumerate((1, -1)):
            tr = bt.simulate(B, Pick({int(i): d}, B, atr), bt.Costs(250, 50, 0), max_hold=HOR, start=int(i), end=int(i) + HOR + 3)
            if tr: ok[j, k] = True; y[j, k] = 1.0 if tr[0]["why"] == "tp" else 0.0
    return y, ok

def make_model(kind, seed=1):
    if kind == "logistic": return LogisticRegression(C=1.0, max_iter=300)
    return lgb.LGBMClassifier(num_leaves=7, n_estimators=100, learning_rate=0.05, min_child_samples=200, subsample=0.7, subsample_freq=1, colsample_bytree=0.8, random_state=seed, verbose=-1, n_jobs=1)

def fit_scores(kind, X, y, ok, tr_rows, Xs_list, shuffle_rng=None):
    sc = StandardScaler().fit(X[tr_rows]) if kind == "logistic" else None
    outs = [[], []]
    for k in (0, 1):
        rows = tr_rows[ok[tr_rows, k]]; yy = y[rows, k].copy()
        if shuffle_rng is not None: shuffle_rng.shuffle(yy)
        Xt = X[rows]; Xt = sc.transform(Xt) if sc else Xt
        m = make_model(kind).fit(Xt, yy)
        for q, Xs in enumerate(Xs_list):
            Z = sc.transform(Xs) if sc else Xs
            outs[k].append(m.predict_proba(Z)[:, 1])
    return [(outs[0][q], outs[1][q]) for q in range(len(Xs_list))]

def decisions(idx_rows, idx, sl, ss, cut):
    dec = {}
    for r, (a, b) in enumerate(zip(sl, ss)):
        m = max(a, b)
        if m >= cut: dec[int(idx[idx_rows[r]])] = 1 if a >= b else -1
    return dec

def folds_def(B, idx):
    q = np.array([B[i][0] // 86400 // 91 for i in idx]); qs = sorted(set(q.tolist())); out = []
    for qq in qs[2:]:
        te = np.where(q == qq)[0]
        if len(te) < 50: continue
        out.append((qq, te))
    return out

def model_pipeline(kind, B, atr, idx, X, y, ok, shuffle_rng=None, cost=bt.Costs(250, 50, 1)):
    trades_all, per_fold = [], []
    for qq, te in folds_def(B, idx):
        tr = np.where(np.arange(len(idx)) < te[0])[0]
        tr = tr[idx[tr] < idx[te[0]] - PURGE]
        nval = int(len(tr) * 0.2); fit_rows = tr[:len(tr) - nval]; val_rows = tr[len(tr) - nval:]
        fit_rows = fit_rows[idx[fit_rows] < idx[val_rows[0]] - PURGE]
        (vl, vs), (tl, ts) = fit_scores(kind, X, y, ok, fit_rows, [X[val_rows], X[te]], shuffle_rng)
        mv = np.maximum(vl, vs); best = None
        for qf in (0.05, 0.10, 0.20, 0.30):
            cut = float(np.quantile(mv, 1 - qf))
            dec = decisions(np.arange(len(val_rows)), idx[val_rows], vl, vs, cut)
            trv = run_trades(B, atr, dec, cost, int(idx[val_rows[0]]), int(idx[val_rows[-1]]) + HOR + 3)
            if len(trv) >= 10:
                mr = sum(t["r_pm"] for t in trv) / len(trv)
                if mr > 0 and (best is None or mr > best[0]): best = (mr, cut, qf)
        if best is None: per_fold.append({"q": int(qq), "n": 0, "note": "no-trade"}); continue
        dec = decisions(np.arange(len(te)), idx[te], tl, ts, best[1])
        lo, hi = int(idx[te[0]]), int(idx[te[-1]]) + HOR + 3
        trs = run_trades(B, atr, dec, cost, lo, hi)
        per_fold.append({"q": int(qq), "n": len(trs), "meanR_pm": (sum(t["r_pm"] for t in trs) // len(trs)) if trs else 0, "sel_q": best[2], "val_meanR_pm": int(best[0]), "lo": lo, "hi": hi, "dec": dec})
        trades_all += trs
    return trades_all, per_fold

def summarize(trs): s = bt.stats(trs); return s

def main(bars_path, out_json, which):
    pre = open(os.path.join(os.path.dirname(__file__), "prereg_v11.json"), "rb").read(); prehash = hashlib.sha256(pre).hexdigest(); P = json.loads(pre)
    assert ingest.sha256_file(bars_path) == P["data"]["bars_sha256"]
    cut = P["split"]["dev_end_unix"]; B = [b for b in ingest.read_bars(bars_path) if b[0] < cut]
    atr = atr_arr(B); idx, X, ret12 = features(B, atr)
    cache = "/tmp/hd/v11_labels.npz"
    if os.path.exists(cache): z = np.load(cache); y, ok = z["y"], z["ok"]
    else: y, ok = labels(B, atr, idx); np.savez(cache, y=y, ok=ok)
    print("dev bars", len(B), "samples", len(idx), "prereg", prehash[:12], "label base rate long/short", y[ok[:, 0], 0].mean().round(3), y[ok[:, 1], 1].mean().round(3), flush=True)
    res = {"prereg_sha256": prehash, "bars_sha256": P["data"]["bars_sha256"], "dev_bars": len(B)}
    folds = folds_def(B, idx); print("test folds", len(folds), flush=True)
    stress = {0: bt.Costs(250, 50, 0), 1: bt.Costs(250, 50, 1), 1.5: bt.Costs(375, 75, 1), 2: bt.Costs(250, 50, 2), 3: bt.Costs(250, 50, 3)}
    if which == "baselines":
        for name, f in (("always_long", lambda r: 1), ("momentum", lambda r: 1 if r > 0 else -1), ("reversion", lambda r: -1 if r > 0 else 1)):
            row = {}
            for m, cst in stress.items():
                trs = []
                for qq, te in folds:
                    dec = {int(idx[r]): f(ret12[r]) for r in te}
                    trs += run_trades(B, atr, dec, cst, int(idx[te[0]]), int(idx[te[-1]]) + HOR + 3)
                row["x%s" % m] = bt.stats(trs)
                if m == 1:
                    rr = [t["r_pm"] for t in trs]; row["ci_x1"] = bt.block_bootstrap_ci(rr, reps=4000, lo=0, hi=999) if len(rr) > 10 else None
                    row["sd_r_pm"] = float(np.std(rr)) if rr else None
            res[name] = row; print(name, "n", row["x1"].get("n"), "meanR pm 0x/1x/1.5x/2x/3x", [row["x%s" % m].get("mean_r_pm") for m in stress], "win%", row["x1"].get("win_pct10", 0) / 10, flush=True)
    else:
        kind = which
        real, pf = model_pipeline(kind, B, atr, idx, X, y, ok)
        row = {"folds": [{k: v for k, v in f.items() if k != "dec"} for f in pf]}
        for m, cst in stress.items():
            trs = []
            for f in pf:
                if f["n"]: trs += run_trades(B, atr, f["dec"], cst, f["lo"], f["hi"])
            row["x%s" % m] = bt.stats(trs)
            if m == 1:
                rr = [t["r_pm"] for t in trs]; row["ci_x1"] = bt.block_bootstrap_ci(rr, reps=4000, lo=0, hi=999) if len(rr) > 10 else None
                row["sd_r_pm"] = float(np.std(rr)) if rr else None
        row["folds_with_trades"] = sum(1 for f in pf if f["n"] >= 5); row["folds_pos"] = sum(1 for f in pf if f["n"] >= 5 and f["meanR_pm"] > 0)
        print(kind, "folds", row["folds"], flush=True)
        print(kind, "n", row["x1"].get("n"), "meanR pm 0x/1x/1.5x/2x/3x", [row["x%s" % m].get("mean_r_pm") for m in stress], "win%", row["x1"].get("win_pct10", 0) / 10, "ci", row.get("ci_x1"), "folds+", row["folds_pos"], "/", row["folds_with_trades"], flush=True)
        # random-entry null, matched rate per fold
        rng = random.Random(99); nulls = []
        for _ in range(200):
            trs = []
            for f, (qq, te) in zip(pf, folds):
                if not f["n"]: continue
                p = min(1.0, 1.5 * f["n"] / len(te)); dec = {int(idx[r]): rng.choice((1, -1)) for r in te if rng.random() < p}
                trs += run_trades(B, atr, dec, stress[1], f["lo"], f["hi"])
            if trs: nulls.append(sum(t["r_pm"] for t in trs) // len(trs))
        nulls.sort(); row["random_null_r_pm"] = {"p50": nulls[len(nulls) // 2], "p97.5": nulls[int(len(nulls) * .975)]} if nulls else None
        print(kind, "random null", row["random_null_r_pm"], flush=True)
        reps = 20 if kind == "logistic" else 10; sh = []
        for s in range(reps):
            t_, pf_ = model_pipeline(kind, B, atr, idx, X, y, ok, shuffle_rng=np.random.RandomState(1000 + s))
            sh.append(sum(t["r_pm"] for t in t_) // len(t_) if t_ else 0)
        row["shuffled_null_r_pm"] = {"reps": reps, "max": max(sh), "median": sorted(sh)[reps // 2], "all": sh}
        print(kind, "shuffled null", row["shuffled_null_r_pm"], flush=True)
        res[kind] = row
    json.dump(res, open(out_json, "w"), indent=1, default=float)

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3])
