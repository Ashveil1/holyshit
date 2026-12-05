# stage 0 addendum: small KAN contender. prereg_s0b.json. AI-authored / not human-validated
# ENGINEERING CHECK: synthetic data only, not a trial, consumes no ledger N. No real market data.
# Re-runs the s0 sims (same pinned seeds) plus a 2-layer B-spline KAN, and verifies the
# oracle/ridge_band/qlearn means reproduce res_s0.json.
import numpy as np, pandas as pd, json, hashlib

H = hashlib.sha256(open('trader/prereg_s0b.json','rb').read()).hexdigest()[:12]

SIGMA_BAR = 0.01
ALPHA, BETA = 0.08, 0.90
OMEGA = SIGMA_BAR**2 * (1 - ALPHA - BETA)
PHI = 0.98
DELTAS = [0.005, 0.02, 0.08]
COST_RATIOS = [0.001, 0.01]
SEEDS = list(range(20))
N_TRAIN, N_TEST, BURN = 20000, 20000, 500
POWER_TEST_LENS = [750, 3000]
RV_WIN = 100
WARM = 150

# ---- pinned KAN (must match prereg_s0b.json exactly) ----
KAN_HID = 4            # hidden width, architecture 10-4-1
KAN_K = 3              # B-spline order (cubic)
KAN_G = 5              # grid intervals on [-3,3]
KNOTS = np.array([-3.,-3.,-3.,-3.,-1.8,-0.6,0.6,1.8,3.,3.,3.,3.])
NB = len(KNOTS) - KAN_K - 1   # 8 basis functions per edge
KAN_EPOCHS, KAN_LR = 5, 0.01

def bspline_basis_order(x, k):
    x = np.clip(x, KNOTS[0], KNOTS[-1] - 1e-12)[..., None]
    t = KNOTS
    B = ((x >= t[:-1]) & (x < t[1:])).astype(float)
    for d in range(1, k + 1):
        den1 = t[d:len(t)-1] - t[:len(t)-1-d]
        den2 = t[d+1:len(t)] - t[1:len(t)-d]
        t1 = np.where(den1 > 0, (x - t[:len(t)-1-d]) / np.where(den1 > 0, den1, 1), 0) * B[..., :-1]
        t2 = np.where(den2 > 0, (t[d+1:len(t)] - x) / np.where(den2 > 0, den2, 1), 0) * B[..., 1:]
        B = t1 + t2
    return B

def dbspline(x, k):
    Bm1 = bspline_basis_order(x, k - 1)
    t = KNOTS
    den_a = t[k:len(t)-1] - t[:len(t)-1-k]
    den_b = t[k+1:len(t)] - t[1:len(t)-k]
    Da = np.where(den_a > 0, k / np.where(den_a > 0, den_a, 1), 0) * Bm1[..., :-1]
    Db = np.where(den_b > 0, k / np.where(den_b > 0, den_b, 1), 0) * Bm1[..., 1:]
    return Da - Db

def kan_train(X, y):
    # X (n,10) vol-scaled features, y (n,) next-bar return. Adam, full batch, MSE.
    rng = np.random.default_rng(3)
    c1 = rng.normal(0, 0.05, (X.shape[1], KAN_HID, NB)); b1 = np.zeros(KAN_HID)
    c2 = rng.normal(0, 0.05, (KAN_HID, NB)); b2 = np.zeros(1)
    params = [c1, b1, c2, b2]
    m = [np.zeros_like(p) for p in params]; v = [np.zeros_like(p) for p in params]
    Xc = np.clip(X, -3, 3)
    B1 = bspline_basis_order(Xc, KAN_K)          # (n,10,NB) fixed, inputs are data
    n = len(y); step = 0
    for ep in range(KAN_EPOCHS):
        h = np.einsum('nik,ijk->nj', B1, c1) + b1
        hclip = np.clip(h, -3, 3); inrange = (h > -3) & (h < 3)
        B2 = bspline_basis_order(hclip, KAN_K)   # (n,4,NB)
        dB2 = dbspline(hclip, KAN_K)
        yhat = np.einsum('njk,jk->n', B2, c2) + b2[:, None].ravel()[0]
        err = (yhat - y) * (2.0 / n)
        g_c2 = np.einsum('n,njk->jk', err, B2); g_b2 = np.array([err.sum()])
        dh = err[:, None] * np.einsum('njk,jk->nj', dB2, c2) * inrange
        g_c1 = np.einsum('nj,nik->ijk', dh, B1); g_b1 = dh.sum(axis=0)
        grads = [g_c1, g_b1, g_c2, g_b2]
        for i in range(4):
            step += 1
            m[i] = 0.9 * m[i] + 0.1 * grads[i]
            v[i] = 0.999 * v[i] + 0.001 * grads[i]**2
            mh = m[i] / (1 - 0.9**step); vh = v[i] / (1 - 0.999**step)
            params[i] = params[i] - KAN_LR * mh / (np.sqrt(vh) + 1e-8)
        c1, b1, c2, b2 = params
    return c1, b1, c2, b2

def kan_predict(X, c1, b1, c2, b2):
    Xc = np.clip(X, -3, 3)
    ok = np.isfinite(Xc).all(axis=1)
    Xf = np.where(ok[:, None], Xc, 0.0)
    B1 = bspline_basis_order(Xf, KAN_K)
    h = np.clip(np.einsum('nik,ijk->nj', B1, c1) + b1, -3, 3)
    B2 = bspline_basis_order(h, KAN_K)
    yhat = np.einsum('njk,jk->n', B2, c2) + b2[0]
    return np.where(ok, yhat, np.nan)

def simulate(cell_idx, seed):
    delta = DELTAS[cell_idx // len(COST_RATIOS)]
    rng = np.random.default_rng(100000 * cell_idx + seed)
    n = BURN + N_TRAIN + N_TEST
    sa = np.sqrt(delta * SIGMA_BAR**2 * (1 - PHI**2))
    a = np.zeros(n); eps_a = rng.normal(0, sa, n)
    for t in range(1, n):
        a[t] = PHI * a[t-1] + eps_a[t]
    z = rng.normal(0, 1, n)
    sig2 = np.empty(n); sig2[0] = SIGMA_BAR**2
    r = np.empty(n); r[0] = a[0] + SIGMA_BAR * z[0]
    for t in range(1, n):
        sig2[t] = OMEGA + ALPHA * (r[t-1] - a[t-1])**2 + BETA * sig2[t-1]
        r[t] = a[t] + np.sqrt(sig2[t]) * z[t]
    return r[BURN:], a[BURN:]

def positions(r, a, c):
    n = len(r)
    rs = pd.Series(r)
    rv = rs.rolling(RV_WIN, min_periods=20).std().values
    rv = np.where(np.isfinite(rv) & (rv > 0), rv, np.nan)
    e_or = np.sign(PHI * a)
    L = 10
    X = np.full((n, L), np.nan)
    for k in range(L):
        X[k+1:, k] = r[:n-k-1]
    X = X / rv[:, None]
    y = np.empty(n); y[:-1] = r[1:]; y[-1] = np.nan
    tr = np.arange(WARM, N_TRAIN)
    ok = np.isfinite(X[tr]).all(axis=1) & np.isfinite(rv[tr])
    Xt, yt = X[tr][ok], y[tr][ok]
    beta = np.linalg.solve(Xt.T @ Xt + 1.0 * np.eye(L), Xt.T @ yt)
    pred = X @ beta
    def band(p):
        e = np.zeros(n)
        for t in range(n):
            v = p[t]
            if not np.isfinite(v):
                e[t] = e[t-1] if t else 0.0
            elif v > c: e[t] = 1.0
            elif v < -c: e[t] = -1.0
            else: e[t] = e[t-1] if t else 0.0
        return e
    e_ri = band(pred)
    # KAN on the same features and target
    c1, b1, c2, b2 = kan_train(Xt, yt)
    e_kan = band(kan_predict(X, c1, b1, c2, b2))
    # tabular Q-learner (unchanged from run_s0)
    s5 = rs.rolling(5).sum().values / (np.sqrt(5) * rv)
    trv = s5[WARM:N_TRAIN]; trv = trv[np.isfinite(trv)]
    edges = np.quantile(trv, [0.10, 0.25, 0.45, 0.55, 0.75, 0.90])
    bkt = np.clip(np.digitize(s5, edges), 0, 6)
    Q = np.zeros((7 * 3, 3)); A = np.array([-1.0, 0.0, 1.0])
    rng_q = np.random.default_rng(7)
    pos = 0
    for t in range(WARM, N_TRAIN - 1):
        if not np.isfinite(s5[t]):
            continue
        st = bkt[t] * 3 + (pos + 1)
        ai = rng_q.integers(3) if rng_q.random() < 0.1 else int(np.argmax(Q[st]))
        rew = A[ai] * r[t+1] - c * abs(A[ai] - pos)
        nst = bkt[t+1] * 3 + (int(A[ai]) + 1) if np.isfinite(s5[t+1]) else st
        Q[st, ai] += 0.1 * (rew + 0.9 * Q[nst].max() - Q[st, ai])
        pos = int(A[ai])
    e_rl = np.zeros(n); pos = 0
    for t in range(N_TRAIN, n):
        if np.isfinite(s5[t]):
            pos = int(A[int(np.argmax(Q[bkt[t] * 3 + (pos + 1)]))])
        e_rl[t] = pos
    return e_or, e_ri, e_rl, e_kan

def net_pnl(r, e, c, lo, hi):
    pnl = e[lo:hi] * r[lo+1:hi+1] - c * np.abs(np.diff(e[lo-1:hi]))
    return float(pnl.mean())

CONT = ['oracle', 'ridge_band', 'qlearn', 'kan']
rows = []
for ci in range(len(DELTAS) * len(COST_RATIOS)):
    delta = DELTAS[ci // len(COST_RATIOS)]; cr = COST_RATIOS[ci % len(COST_RATIOS)]
    per = {k: [] for k in CONT}
    power = {L: {k: [] for k in CONT} for L in POWER_TEST_LENS}
    for seed in SEEDS:
        r, a = simulate(ci, seed)
        c = cr * float(np.median(np.abs(r[:N_TRAIN])))
        e_or, e_ri, e_rl, e_kan = positions(r, a, c)
        for k, e in zip(CONT, [e_or, e_ri, e_rl, e_kan]):
            per[k].append(net_pnl(r, e, c, N_TRAIN, N_TRAIN + N_TEST - 1))
            for L in POWER_TEST_LENS:
                power[L][k].append(net_pnl(r, e, c, N_TRAIN, N_TRAIN + L))
    def tstat(v):
        v = np.array(v); return float(v.mean() / (v.std(ddof=1) / np.sqrt(len(v))))
    def tdiff(a, b):
        d = np.array(a) - np.array(b)
        return float(d.mean() / (d.std(ddof=1) / np.sqrt(len(d))))
    row = {'delta': delta, 'cost_ratio': cr,
           'mean_net_pnl_per_bar': {k: float(np.mean(v)) for k, v in per.items()},
           'tstat_across_seeds': {k: tstat(v) for k, v in per.items()},
           'kan_vs_ridge_band': {'mean_diff': float(np.mean(per['kan']) - np.mean(per['ridge_band'])),
                                 'tstat_paired_diff': tdiff(per['kan'], per['ridge_band'])}}
    row['power_check'] = {str(L): {'tstat_across_seeds': {k: tstat(v) for k, v in p.items()}}
                          for L, p in power.items()}
    rows.append(row)

# reproduction check vs res_s0.json
prev = json.load(open('trader/ledger/res_s0.json'))
diffs = []
for c_new, c_old in zip(rows, prev['cells']):
    for k in ['oracle', 'ridge_band', 'qlearn']:
        diffs.append(abs(c_new['mean_net_pnl_per_bar'][k] - c_old['mean_net_pnl_per_bar'][k]))
repro = {'max_abs_diff_vs_res_s0': float(max(diffs)), 'pass': bool(max(diffs) < 1e-12)}

res = {'prereg_sha': H, 'addendum_to': prev['prereg_sha'],
       'label': 'AI-authored / not human-validated ENGINEERING CHECK (synthetic data only, not a trial, no N consumed)',
       'kan_spec': {'arch': '10-4-1', 'spline_order': KAN_K, 'grid_intervals': KAN_G, 'basis_per_edge': NB,
                    'epochs': KAN_EPOCHS, 'lr': KAN_LR, 'init': 'N(0,0.05), rng default_rng(3)',
                    'params': int(10*KAN_HID*NB + KAN_HID + KAN_HID*NB + 1)},
       'reproduction_check': repro,
       'cells': rows}
print(json.dumps(res, indent=1))
json.dump(res, open('trader/ledger/res_s0b.json', 'w'), indent=1)
