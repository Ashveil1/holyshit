"""v12: Laya 0.5 frozen-reader features + logistic heads vs hourly LightGBM, v10 protocol. DEV only. AI-authored / not human-validated."""
import sys, os, json, hashlib, random
import numpy as np
sys.path.insert(0, os.path.dirname(__file__))
import run_v10 as R, bt, ingest
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
R.STEP = 12
_orig = R.fit_scores

def make_fit_scores(F):
    def fit_scores(kind, X, y, ok, tr_rows, Xs_list, shuffle_rng=None):
        # X rows are sample positions in column 0; features come from F
        pos = lambda M: M[:, 0].astype(int)
        sc = StandardScaler().fit(F[pos(X[tr_rows])])
        outs = [[], []]
        for k in (0, 1):
            rows = tr_rows[ok[tr_rows, k]]; yy = y[rows, k].copy()
            if shuffle_rng is not None: shuffle_rng.shuffle(yy)
            m = LogisticRegression(C=1.0, max_iter=300).fit(sc.transform(F[pos(X[rows])]), yy)
            for q, Xs in enumerate(Xs_list): outs[k].append(m.predict_proba(sc.transform(F[pos(Xs)]))[:, 1])
        return [(outs[0][q], outs[1][q]) for q in range(len(Xs_list))]
    return fit_scores

def main(bars_path, base_npz, feat_path, out_json, which):
    pre = open(os.path.join(os.path.dirname(__file__), "prereg_v12.json"), "rb").read(); prehash = hashlib.sha256(pre).hexdigest()
    B = [b for b in ingest.read_bars(bars_path) if b[0] < 1704067200]
    atr = R.atr_arr(B); z = np.load(base_npz); idx, X, ret12, y, ok = z["idx"], z["X"], z["ret12"], z["y"], z["ok"]
    if which == "lightgbm_hourly": kind, XX = "lightgbm", X
    else:
        F = np.load(feat_path).astype(np.float32); n = len(F); print("features", F.shape, "of", len(idx), "samples", flush=True)
        assert n == len(idx), "feature matrix must cover every sample"
        R.fit_scores = make_fit_scores(F); kind, XX = "logistic", np.arange(len(idx), dtype=float).reshape(-1, 1)
    print(which, "prereg", prehash[:12], "samples", len(idx), flush=True)
    folds = R.folds_def(B, idx)
    stress = {0: bt.Costs(250, 50, 0), 1: bt.Costs(250, 50, 1), 1.5: bt.Costs(375, 75, 1), 2: bt.Costs(250, 50, 2), 3: bt.Costs(250, 50, 3)}
    import pickle; ck = out_json + ".ckpt"; CK = pickle.load(open(ck, "rb")) if os.path.exists(ck) else {}
    sv = lambda: pickle.dump(CK, open(ck, "wb"))
    if "main" not in CK: CK["main"] = R.model_pipeline(kind, B, atr, idx, XX, y, ok); sv()
    real, pf = CK["main"]
    row = {"which": which, "folds": [{k: v for k, v in f.items() if k != "dec"} for f in pf]}
    for m, cst in stress.items():
        trs = []
        for f in pf:
            if f["n"]: trs += R.run_trades(B, atr, f["dec"], cst, f["lo"], f["hi"])
        row["x%s" % m] = bt.stats(trs)
        if m == 1:
            rr = [t["r_pm"] for t in trs]; row["ci_x1"] = bt.block_bootstrap_ci(rr, reps=4000, lo=0, hi=999) if len(rr) > 10 else None
            row["sd_r_pm"] = float(np.std(rr)) if rr else None
    row["folds_with_trades"] = sum(1 for f in pf if f["n"] >= 5); row["folds_pos"] = sum(1 for f in pf if f["n"] >= 5 and f["meanR_pm"] > 0)
    print(which, "n", row["x1"].get("n"), "meanR pm 0x/1x/1.5x/2x/3x", [row["x%s" % m].get("mean_r_pm") for m in stress], "win%", row["x1"].get("win_pct10", 0) / 10, "ci", row.get("ci_x1"), "folds+", row["folds_pos"], "/", row["folds_with_trades"], flush=True)
    rng = random.Random(99); nulls = []
    for _ in range(200):
        trs = []
        for f, (qq, te) in zip(pf, folds):
            if not f["n"]: continue
            p = min(1.0, 1.5 * f["n"] / len(te)); dec = {int(idx[r]): rng.choice((1, -1)) for r in te if rng.random() < p}
            trs += R.run_trades(B, atr, dec, stress[1], f["lo"], f["hi"])
        if trs: nulls.append(sum(t["r_pm"] for t in trs) // len(trs))
    nulls.sort(); row["random_null_r_pm"] = {"p50": nulls[len(nulls) // 2], "p97.5": nulls[int(len(nulls) * .975)]} if nulls else None
    print(which, "random null", row["random_null_r_pm"], flush=True)
    sh = CK.setdefault("sh", [])
    for s in range(len(sh), 10):
        t_, _ = R.model_pipeline(kind, B, atr, idx, XX, y, ok, shuffle_rng=np.random.RandomState(1000 + s))
        sh.append(sum(t["r_pm"] for t in t_) // len(t_) if t_ else 0); sv()
    row["shuffled_null_r_pm"] = {"reps": 10, "max": max(sh), "median": sorted(sh)[5], "all": sh}
    print(which, "shuffled null", row["shuffled_null_r_pm"], flush=True)
    json.dump({"prereg_sha256": prehash, which: row}, open(out_json, "w"), indent=1, default=float)

if __name__ == "__main__":
    main(*sys.argv[1:6])
