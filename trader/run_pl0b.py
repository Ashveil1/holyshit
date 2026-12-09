# plasticity synthetic engineering check, AMENDMENT pl0b. prereg_pl0b.json. AI-authored / not human-validated
# ENGINEERING CHECK: synthetic data only, not a trial, consumes no ledger N. No real market data.
# Amendment of pl0 (prereg_sha 6246927316f8): replaces ONLY the diverged B2 forgetting-factor RLS
# baseline with B2r, a regularized strict-stability RLS (effective-step clamp with a fixed margin
# below 2 after arXiv:2612.10530, covariance symmetrisation + injection, bounded-trace reset).
# All other arms, models, seeds, streams, metrics and the gate rule are identical to pl0.
import numpy as np, json, hashlib, os, time, glob
from multiprocessing import Pool

H = hashlib.sha256(open('trader/prereg_pl0b.json', 'rb').read()).hexdigest()[:12]
SMOKE = os.environ.get('HS_SMOKE') == '1'
MERGE = os.environ.get('HS_MERGE') == '1'
PART = os.environ.get('HS_PART', '')  # 'arm:seed,seed' runs one arm on given seeds, writes a part file
PART_DIR = '/tmp/pl0b_parts'

# ---- pinned parameters (must match prereg_pl0b.json) ----
D_IN, K_REG, HID_T, HID_M = 20, 4, 16, 32
N_STEPS = 8000 if SMOKE else 50000
WARM = 2000 if SMOKE else 5000
SEEDS = list(range(1000, 1002 if SMOKE else 1020))
LABEL_DELAY = 5
ARMS = {'abrupt200': dict(kind='regime', T=200, r2=0.5),
        'abrupt2000': dict(kind='regime', T=2000, r2=0.5),
        'drift': dict(kind='drift', r2=0.5, step=0.005),
        'lowsnr': dict(kind='regime', T=500, r2=0.02),
        'stationary': dict(kind='stationary', r2=0.5)}
MU_P, CAP_P = 0.02, 0.5          # plastic: NLMS step, residual norm cap = CAP_P * ||w0||
LAM_RLS, DELTA_RLS = 0.995, 10.0          # same forgetting factor and P0 as pl0's B2
DELTA_STAB, RHO_INJ, TRACE_MAX = 0.5, 1e-4, 3.3e5  # B2r stabilisers: margin below 2, injection, trace cap
REFIT_R, WIN_B1, WIN_B3, RIDGE, LIB_MAX = 500, 2000, 1000, 1.0, 8
ETA_B3, ALPHA_B3 = 0.5, 0.01
ORACLE_N, ORACLE_DRIFT_EVERY, ORACLE_DRIFT_N = 20000, 250, 3000
ADAM_EPOCHS, ADAM_LR = 300, 0.01
BOOT, REC_WIN = 2000, 50
MODELS = ['F', 'P', 'B1', 'B2r', 'B3', 'O']


def teacher_params(rng):
    return rng.normal(0, 1 / np.sqrt(D_IN), (HID_T, D_IN)), rng.normal(0, 1 / np.sqrt(HID_T), HID_T)


def tfun(p, X):
    return np.tanh(X @ p[0].T) @ p[1]


def train_base(X, y, rng):
    W1 = rng.normal(0, 1 / np.sqrt(D_IN), (HID_M, D_IN)); b1 = np.zeros(HID_M)
    w2 = rng.normal(0, 1 / np.sqrt(HID_M), HID_M); b2 = 0.0
    P = [W1, b1, w2, np.array([b2])]
    m = [np.zeros_like(p) for p in P]; v = [np.zeros_like(p) for p in P]
    n = len(y)
    for ep in range(1, ADAM_EPOCHS + 1):
        Hh = np.tanh(X @ P[0].T + P[1]); yh = Hh @ P[2] + P[3][0]
        e = 2.0 * (yh - y) / n
        g2 = Hh.T @ e; gb2 = np.array([e.sum()])
        dH = np.outer(e, P[2]) * (1 - Hh ** 2)
        g1 = dH.T @ X; gb1 = dH.sum(0)
        for i, g in enumerate([g1, gb1, g2, gb2]):
            m[i] = 0.9 * m[i] + 0.1 * g; v[i] = 0.999 * v[i] + 0.001 * g * g
            P[i] = P[i] - ADAM_LR * (m[i] / (1 - 0.9 ** ep)) / (np.sqrt(v[i] / (1 - 0.999 ** ep)) + 1e-8)
    return P


def feats(P, X):
    return np.hstack([np.tanh(X @ P[0].T + P[1]), np.ones((len(X), 1))])


def ridge(Hm, y):
    A = Hm.T @ Hm + RIDGE * np.eye(Hm.shape[1])
    return np.linalg.solve(A, Hm.T @ y)


def run_one(args):
    arm, seed = args
    cfg = ARMS[arm]
    rng = np.random.default_rng(7919 * (list(ARMS).index(arm) + 1) + seed)
    X = rng.normal(0, 1, (N_STEPS, D_IN))
    # teachers and clean signal
    reg = np.zeros(N_STEPS, dtype=int)
    if cfg['kind'] == 'regime':
        T = [teacher_params(rng) for _ in range(K_REG)]
        cur = int(rng.integers(K_REG))
        for t in range(N_STEPS):
            if t > 0 and rng.random() < 1.0 / cfg['T']:
                cur = int((cur + rng.integers(1, K_REG)) % K_REG)
            reg[t] = cur
        yc = np.empty(N_STEPS)
        for k in range(K_REG):
            idx = reg == k
            yc[idx] = tfun(T[k], X[idx])
        snaps = None
    elif cfg['kind'] == 'stationary':
        T = [teacher_params(rng)]
        yc = tfun(T[0], X); snaps = None
    else:
        p = list(teacher_params(rng)); yc = np.empty(N_STEPS); snaps = {}
        for t in range(N_STEPS):
            yc[t] = np.tanh(p[0] @ X[t]) @ p[1]
            if t % ORACLE_DRIFT_EVERY == 0:
                snaps[t] = (p[0].copy(), p[1].copy())
            p[0] = p[0] + cfg['step'] * rng.normal(0, 1, p[0].shape) / np.sqrt(D_IN)
            p[1] = p[1] + cfg['step'] * rng.normal(0, 1, p[1].shape) / np.sqrt(HID_T)
        T = None
    nsd = np.sqrt(np.var(yc) * (1 - cfg['r2']) / cfg['r2'])
    y = yc + rng.normal(0, nsd, N_STEPS)
    ysd2 = float(np.var(y[:WARM]))
    # frozen base, trained on warmup stream only
    Pm = train_base(X[:WARM], y[:WARM], rng)
    Hf = feats(Pm, X)                     # (N, 33)
    dm = Hf.shape[1]
    w0 = ridge(Hf[:WARM], y[:WARM])
    # oracle readouts
    if cfg['kind'] == 'drift':
        wo_cache = {}
        for s, (a, b) in snaps.items():
            Xo = rng.normal(0, 1, (ORACLE_DRIFT_N, D_IN)); yo = np.tanh(Xo @ a.T) @ b + rng.normal(0, nsd, ORACLE_DRIFT_N)
            wo_cache[s] = ridge(feats(Pm, Xo), yo)
    else:
        wo_reg = []
        for k in range(len(T)):
            Xo = rng.normal(0, 1, (ORACLE_N, D_IN)); yo = tfun(T[k], Xo) + rng.normal(0, nsd, ORACLE_N)
            wo_reg.append(ridge(feats(Pm, Xo), yo))
    # online state
    wP = w0.copy(); cap = CAP_P * np.linalg.norm(w0)
    wB1 = w0.copy()
    wR = w0.copy(); PR = np.eye(dm) * DELTA_RLS; resets = 0
    lib = [w0.copy()]; lw = np.array([1.0])
    err = {k: np.full(N_STEPS, np.nan) for k in MODELS}
    tm = {'P': 0.0, 'B2r': 0.0, 'B1': 0.0, 'B3': 0.0}
    for t in range(WARM, N_STEPS):
        h = Hf[t]
        # --- predict (label y[t] unknown to online models) ---
        c0 = time.perf_counter(); pP = h @ wP; tm['P'] += time.perf_counter() - c0
        c0 = time.perf_counter(); pR = h @ wR; tm['B2r'] += time.perf_counter() - c0
        c0 = time.perf_counter(); pB1 = h @ wB1; tm['B1'] += time.perf_counter() - c0
        c0 = time.perf_counter(); pB3 = float(lw @ (np.array(lib) @ h)); tm['B3'] += time.perf_counter() - c0
        if cfg['kind'] == 'drift':
            wo = wo_cache[(t // ORACLE_DRIFT_EVERY) * ORACLE_DRIFT_EVERY]
        else:
            wo = wo_reg[reg[t]]
        yt = y[t]
        err['F'][t] = (h @ w0 - yt) ** 2; err['P'][t] = (pP - yt) ** 2
        err['B1'][t] = (pB1 - yt) ** 2; err['B2r'][t] = (pR - yt) ** 2
        err['B3'][t] = (pB3 - yt) ** 2; err['O'][t] = (h @ wo - yt) ** 2
        # --- update with the label that has resolved: sample u = t - LABEL_DELAY ---
        u = t - LABEL_DELAY
        assert u < t and u >= WARM - LABEL_DELAY
        if u >= 0:
            hu, yu = Hf[u], y[u]
            c0 = time.perf_counter()
            e = yu - hu @ wP
            wP = wP + MU_P * e * hu / (1e-6 + hu @ hu)
            d = wP - w0; nd = np.linalg.norm(d)
            if nd > cap:
                wP = w0 + d * (cap / nd)
            tm['P'] += time.perf_counter() - c0
            c0 = time.perf_counter()
            # B2r: regularised strict-stability RLS (the only change vs pl0)
            Ph = PR @ hu; gk = Ph / (LAM_RLS + hu @ Ph)
            a = float(hu @ gk)              # effective step size h'g of this update
            if a <= 0.0:                    # covariance lost positive-definiteness: skip update, reset
                PR = np.eye(dm) * DELTA_RLS; resets += 1
            else:
                if a > 2.0 - DELTA_STAB:    # clamp effective step to a fixed margin below 2
                    gk = gk * ((2.0 - DELTA_STAB) / a)
                wR = wR + gk * (yu - hu @ wR)
                PR = (PR - np.outer(gk, Ph)) / LAM_RLS
                PR = 0.5 * (PR + PR.T) + RHO_INJ * np.eye(dm)
                if np.trace(PR) > TRACE_MAX:   # covariance windup: reset
                    PR = np.eye(dm) * DELTA_RLS; resets += 1
            tm['B2r'] += time.perf_counter() - c0
            c0 = time.perf_counter()
            lo = np.array(lib) @ hu
            lw = lw * np.exp(-ETA_B3 * (lo - yu) ** 2 / ysd2); lw = lw / lw.sum()
            lw = (1 - ALPHA_B3) * lw + ALPHA_B3 / len(lw)
            tm['B3'] += time.perf_counter() - c0
        if (t - WARM) % REFIT_R == 0 and t - LABEL_DELAY - 1 >= WARM:
            hi = t - LABEL_DELAY
            c0 = time.perf_counter()
            lo1 = max(0, hi - WIN_B1); wB1 = ridge(Hf[lo1:hi], y[lo1:hi])
            tm['B1'] += time.perf_counter() - c0
            c0 = time.perf_counter()
            lo3 = max(0, hi - WIN_B3); wn = ridge(Hf[lo3:hi], y[lo3:hi])
            lib.append(wn); lw = np.append(lw, 1.0 / (len(lw) + 1)); lw = lw / lw.sum()
            if len(lib) > LIB_MAX + 1:
                lib.pop(1); lw = np.delete(lw, 1); lw = lw / lw.sum()
            tm['B3'] += time.perf_counter() - c0
    sl = slice(WARM, N_STEPS)
    L = {k: float(np.mean(v[sl])) for k, v in err.items()}
    out = {'arm': arm, 'seed': seed, 'n_steps': N_STEPS, 'warmup': WARM, 'L': L, 'time': tm,
           'B2r_resets': resets, 'noise_sd': float(nsd),
           'oracle_r2_est': float(1 - L['O'] / np.var(y[sl]))}
    if cfg['kind'] == 'regime':
        seen = set([reg[WARM]]); post, recur = [], []
        for t in range(WARM + 1, N_STEPS - REC_WIN):
            if reg[t] != reg[t - 1]:
                (recur if reg[t] in seen else post).append(t); seen.add(reg[t])
        rr = lambda ts, k: float(np.mean([np.mean(err[k][t:t + REC_WIN]) for t in ts])) if ts else None
        out['recur_n'] = len(recur)
        out['recur_loss'] = {k: rr(recur, k) for k in MODELS}
    return out


def boot_ci(x, stat, rng):
    x = np.asarray(x); n = len(x)
    vals = [stat(x[rng.integers(0, n, n)]) for _ in range(BOOT)]
    return float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))


def aggregate(runs):
    rng = np.random.default_rng(424242)
    summary = {}
    for arm in ARMS:
        R = [r for r in runs if r['arm'] == arm]
        Lm = {k: np.array([r['L'][k] for r in R]) for k in MODELS}
        G = (Lm['F'] - Lm['P']) / (Lm['F'] - Lm['O'])
        bmin = np.minimum(np.minimum(Lm['B1'], Lm['B2r']), Lm['B3'])
        logr = np.log(Lm['P'] / bmin)
        s = {'mean_loss': {k: float(v.mean()) for k, v in Lm.items()},
             'G_mean': float(G.mean()), 'G_ci95': boot_ci(G, np.mean, rng),
             'P_over_best_baseline_geo_ratio': float(np.exp(logr.mean())),
             'P_over_best_baseline_ci95': [float(np.exp(c)) for c in boot_ci(logr, np.mean, rng)],
             'P_over_F_ratio': float((Lm['P'] / Lm['F']).mean()),
             'best_adaptive_by_mean_loss': min(['P', 'B1', 'B2r', 'B3'], key=lambda k: Lm[k].mean()),
             'time_P_over_B2r': float(np.mean([r['time']['P'] for r in R]) / np.mean([r['time']['B2r'] for r in R])),
             'B2r_resets_mean': float(np.mean([r['B2r_resets'] for r in R])),
             'B2r_mean_loss_max_seed': float(Lm['B2r'].max()),
             'oracle_r2_est_mean': float(np.mean([r['oracle_r2_est'] for r in R]))}
        if 'recur_loss' in R[0]:
            s['recur_loss_mean'] = {k: float(np.mean([r['recur_loss'][k] for r in R if r['recur_loss'][k] is not None]))
                                     for k in R[0]['recur_loss']}
            s['recur_n_mean'] = float(np.mean([r['recur_n'] for r in R]))
        summary[arm] = s
    gate = {}
    for arm in ['abrupt200', 'abrupt2000', 'drift']:
        s = summary[arm]
        g = {'a_G>=0.5_and_ciLow>0.3': bool(s['G_mean'] >= 0.5 and s['G_ci95'][0] > 0.3),
             'b_P<=best_baseline_ciHigh<1': bool(s['P_over_best_baseline_ci95'][1] < 1.0),
             'e_time_P<=2xB2r': bool(s['time_P_over_B2r'] <= 2.0)}
        if 'recur_loss_mean' in s:
            g['d_retention_P<=B3'] = bool(s['recur_loss_mean']['P'] <= s['recur_loss_mean']['B3'])
        g['arm_pass'] = all(g.values()); gate[arm] = g
    gate['c_stationary_penalty<=1.02'] = bool(summary['stationary']['P_over_F_ratio'] <= 1.02)
    gate['PLASTICITY_ADDS_SOMETHING'] = bool(all(gate[a]['arm_pass'] for a in ['abrupt200', 'abrupt2000', 'drift'])
                                             and gate['c_stationary_penalty<=1.02'])
    lows = summary['lowsnr']
    gate['lowsnr_prediction_P~F_and_B2r_best'] = bool(0.98 <= lows['P_over_F_ratio'] <= 1.02
                                                      and lows['best_adaptive_by_mean_loss'] == 'B2r')
    bounded = {}
    for arm in ARMS:
        R = [r for r in runs if r['arm'] == arm]
        bounded[arm] = bool(all(r['L']['B2r'] <= 10.0 * r['L']['O'] for r in R))
    gate['pl0b_pred1_B2r_bounded_by_arm'] = bounded
    gate['pl0b_pred1_B2r_bounded_all_arms'] = bool(all(bounded.values()))
    gate['pl0b_pred2_gate_outcome_unchanged_vs_pl0'] = bool(gate['PLASTICITY_ADDS_SOMETHING'] is False)
    res = {'prereg_sha': H, 'smoke': SMOKE, 'amendment_of': 'pl0 prereg_sha 6246927316f8',
           'label': 'AI-authored / not human-validated ENGINEERING CHECK (synthetic data only, not a trial, no N consumed)',
           'citations': ['arXiv:2612.10530 Strict Stability Limits Reliable Counting with Test-Time Gradient Updates (2026-12-07); non-authoritative external theory, grounds only the B2r stabiliser design'],
           'seeds': SEEDS, 'n_steps': N_STEPS, 'warmup': WARM, 'label_delay': LABEL_DELAY,
           'summary': summary, 'gate': gate}
    if not SMOKE:
        pl0 = json.load(open('trader/ledger/res_pl0.json'))
        cc = {arm: max(abs(summary[arm]['mean_loss'][k] - pl0['summary'][arm]['mean_loss'][k])
                       for k in ['F', 'P', 'B1', 'B3', 'O']) for arm in ARMS}
        res['crosscheck_vs_pl0'] = {'shared_models_max_abs_diff_by_arm': cc,
                                    'matches_tol_1e-9': bool(max(cc.values()) < 1e-9)}
    return res


if __name__ == '__main__':
    if MERGE:
        runs = []
        for f in sorted(glob.glob(os.path.join(PART_DIR, 'part_pl0b_*.json'))):
            runs.extend(json.load(open(f)))
        want = {(a, s) for a in ARMS for s in SEEDS}
        got = {(r['arm'], r['seed']) for r in runs}
        assert got == want, f'part coverage mismatch: missing {sorted(want - got)}, extra {sorted(got - want)}'
        assert all(r['n_steps'] == N_STEPS and r['warmup'] == WARM for r in runs), 'part file from a non-pinned run'
        res = aggregate(runs)
        print(json.dumps(res, indent=1))
        json.dump(res, open('trader/ledger/res_pl0b.json', 'w'), indent=1)
    elif PART:
        arm, ss = PART.split(':')
        seeds = [int(x) for x in ss.split(',')]
        assert arm in ARMS and all(s in SEEDS for s in seeds)
        runs = [run_one((arm, s)) for s in seeds]
        os.makedirs(PART_DIR, exist_ok=True)
        fn = os.path.join(PART_DIR, f'part_pl0b_{arm}_{seeds[0]}-{seeds[-1]}.json')
        json.dump(runs, open(fn, 'w'))
        print(f'wrote {fn}: {len(runs)} runs, mean B2r loss {np.mean([r["L"]["B2r"] for r in runs]):.6f}, resets {[r["B2r_resets"] for r in runs]}')
    else:
        tasks = [(a, s) for a in ARMS for s in SEEDS]
        with Pool(min(os.cpu_count() or 1, 8)) as pool:
            runs = pool.map(run_one, tasks)
        res = aggregate(runs)
        print(json.dumps(res, indent=1))
        if not SMOKE:
            json.dump(res, open('trader/ledger/res_pl0b.json', 'w'), indent=1)
