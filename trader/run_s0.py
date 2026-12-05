# stage 0 synthetic engineering check. prereg_s0.json. AI-authored / not human-validated
# ENGINEERING CHECK: synthetic data only, not a trial, consumes no ledger N. No real market data.
import numpy as np, pandas as pd, json, hashlib

H = hashlib.sha256(open('trader/prereg_s0.json','rb').read()).hexdigest()[:12]

# ---- pinned simulator (must match prereg_s0.json exactly) ----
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
WARM = 150          # leading train bars dropped (rv warmup + feature lookback)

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
    # oracle: sign of true conditional mean phi*a_t
    e_or = np.sign(PHI * a)
    # ridge on last 10 vol-scaled returns, normal equations, alpha=1.0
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
    e_ri = np.zeros(n)
    for t in range(n):
        p = pred[t]
        if not np.isfinite(p):
            e_ri[t] = e_ri[t-1] if t else 0.0
        elif p > c: e_ri[t] = 1.0
        elif p < -c: e_ri[t] = -1.0
        else: e_ri[t] = e_ri[t-1] if t else 0.0
    # tabular Q-learner: 7 signal buckets x 3 positions, actions {-1,0,1}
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
    return e_or, e_ri, e_rl

def net_pnl(r, e, c, lo, hi):
    pnl = e[lo:hi] * r[lo+1:hi+1] - c * np.abs(np.diff(e[lo-1:hi]))
    return float(pnl.mean())

rows = []
for ci in range(len(DELTAS) * len(COST_RATIOS)):
    delta = DELTAS[ci // len(COST_RATIOS)]; cr = COST_RATIOS[ci % len(COST_RATIOS)]
    per = {'oracle': [], 'ridge_band': [], 'qlearn': []}
    power = {L: {'oracle': [], 'ridge_band': [], 'qlearn': []} for L in POWER_TEST_LENS}
    for seed in SEEDS:
        r, a = simulate(ci, seed)
        c = cr * float(np.median(np.abs(r[:N_TRAIN])))
        e_or, e_ri, e_rl = positions(r, a, c)
        per['oracle'].append(net_pnl(r, e_or, c, N_TRAIN, N_TRAIN + N_TEST - 1))
        per['ridge_band'].append(net_pnl(r, e_ri, c, N_TRAIN, N_TRAIN + N_TEST - 1))
        per['qlearn'].append(net_pnl(r, e_rl, c, N_TRAIN, N_TRAIN + N_TEST - 1))
        for L in POWER_TEST_LENS:
            power[L]['oracle'].append(net_pnl(r, e_or, c, N_TRAIN, N_TRAIN + L))
            power[L]['ridge_band'].append(net_pnl(r, e_ri, c, N_TRAIN, N_TRAIN + L))
            power[L]['qlearn'].append(net_pnl(r, e_rl, c, N_TRAIN, N_TRAIN + L))
    def tstat(v):
        v = np.array(v); return float(v.mean() / (v.std(ddof=1) / np.sqrt(len(v))))
    row = {'delta': delta, 'cost_ratio': cr,
           'mean_net_pnl_per_bar': {k: float(np.mean(v)) for k, v in per.items()},
           'tstat_across_seeds': {k: tstat(v) for k, v in per.items()}}
    row['gate_ridge_band_t_gt_2'] = bool(row['tstat_across_seeds']['ridge_band'] > 2)
    row['rl_check'] = ('ridge_band mean <= 0, check not applicable'
                       if row['mean_net_pnl_per_bar']['ridge_band'] <= 0 else
                       'pass' if row['mean_net_pnl_per_bar']['qlearn'] >= 0.5 * row['mean_net_pnl_per_bar']['oracle']
                       else 'fail: RL below half of oracle')
    row['power_check'] = {str(L): {'tstat_across_seeds': {k: tstat(v) for k, v in p.items()}}
                          for L, p in power.items()}
    rows.append(row)

res = {'prereg_sha': H,
       'label': 'AI-authored / not human-validated ENGINEERING CHECK (synthetic data only, not a trial, no N consumed)',
       'simulator': {'garch': {'omega': OMEGA, 'alpha': ALPHA, 'beta': BETA}, 'ar1_phi': PHI,
                     'sigma_bar': SIGMA_BAR, 'seeds': SEEDS, 'train': N_TRAIN, 'test': N_TEST},
       'cells': rows}
print(json.dumps(res, indent=1))
json.dump(res, open('trader/ledger/res_s0.json', 'w'), indent=1)
