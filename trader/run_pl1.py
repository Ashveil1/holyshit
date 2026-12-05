# symbolic count-decay plasticity synthetic check. prereg_pl1.json. AI-authored / not human-validated
# ENGINEERING CHECK: synthetic data only, not a trial, no ledger N. Integer-only event-sourced confidence counts with decay.
import numpy as np, json, hashlib
H = hashlib.sha256(open('trader/prereg_pl1.json', 'rb').read()).hexdigest()[:12]
N_EV, N_CTX, WARM, DELAY = 20000, 8, 1000, 5
SEEDS = list(range(2000, 2020))
ARMS = {'stationary': None, 'abrupt500': 500, 'abrupt50': 50}
SHIFTS = [4, 6, 8]; GATE_SHIFT = 6
UNIT = 1024; WIN = 64; BOOT = 2000


def p_fixed(a, b):                      # integer probability in 1/65536 units
    return ((a + UNIT // 2) << 16) // (a + b + UNIT)


class Counts:
    """event-sourced state: integer (a,b) per context, decay via shift. replayable from the log."""
    def __init__(self, shift):
        self.s = shift; self.a = [0] * N_CTX; self.b = [0] * N_CTX
    def update(self, c, x):
        self.a[c] += -(self.a[c] >> self.s) + (UNIT if x else 0)
        self.b[c] += -(self.b[c] >> self.s) + (0 if x else UNIT)
    def digest(self):
        return hashlib.sha256(repr((self.s, self.a, self.b)).encode()).hexdigest()


def gen(arm, seed):
    rng = np.random.default_rng(31 * seed + len(arm))
    ctx = rng.integers(0, N_CTX, N_EV)
    p = np.empty((N_EV, N_CTX))
    cur = rng.choice([0.2, 0.8], N_CTX)
    for t in range(N_EV):
        if ARMS[arm] is not None:
            sw = rng.random(N_CTX) < 1.0 / ARMS[arm]
            cur = np.where(sw, 1.0 - cur, cur)
        p[t] = cur
    x = (rng.random(N_EV) < p[np.arange(N_EV), ctx]).astype(int)
    return ctx, x, p[np.arange(N_EV), ctx]


def ll(px, x):
    px = np.clip(px, 1e-4, 1 - 1e-4)
    return -(x * np.log(px) + (1 - x) * np.log(1 - px))


def run(arm, seed):
    ctx, x, ptrue = gen(arm, seed)
    # frozen: counts from the first WARM events, never updated
    fa = np.zeros(N_CTX); fb = np.zeros(N_CTX)
    cum = Counts(30)          # shift 30 ~ no decay over 20k events (a>>30 == 0)
    dec = {s: Counts(s) for s in SHIFTS}
    for t in range(WARM):
        for m in [cum] + list(dec.values()):
            m.update(ctx[t], x[t])
        (fa if x[t] else fb)[ctx[t]] += 1
    frozen_p = (fa + 0.5) / (fa + fb + 1.0)
    hist = {c: list(x[:WARM][ctx[:WARM] == c][-WIN:]) for c in range(N_CTX)}
    log = []; snaps = {}
    L = {k: [] for k in ['frozen', 'cum'] + [f'dec{s}' for s in SHIFTS] + ['window', 'oracle']}
    for t in range(WARM, N_EV):
        c, xt = ctx[t], x[t]
        L['frozen'].append(ll(frozen_p[c], xt)); L['oracle'].append(ll(ptrue[t], xt))
        L['cum'].append(ll(p_fixed(cum.a[c], cum.b[c]) / 65536.0, xt))
        for s in SHIFTS:
            L[f'dec{s}'].append(ll(p_fixed(dec[s].a[c], dec[s].b[c]) / 65536.0, xt))
        hw = hist[c]; L['window'].append(ll((sum(hw) + 0.5) / (len(hw) + 1.0) if hw else 0.5, xt))
        log.append((int(c), int(xt)))
        u = t - DELAY                        # label resolves DELAY events later
        if u >= WARM:
            assert u < t
            cu, xu = int(ctx[u]), int(x[u])
            cum.update(cu, xu)
            for s in SHIFTS: dec[s].update(cu, xu)
            hist[cu].append(xu); hist[cu] = hist[cu][-WIN:]
            if (u - WARM) % 5000 == 0: snaps[u] = dec[GATE_SHIFT].digest()
    out = {k: float(np.mean(v)) for k, v in L.items()}
    # replay and rollback checks on the gate-shift model, using the applied-update log
    applied = [(int(ctx[u]), int(x[u])) for u in range(WARM, N_EV - DELAY)]
    def build(k):
        m = Counts(GATE_SHIFT)
        for tt in range(WARM): m.update(ctx[tt], x[tt])
        for c_, x_ in applied[:k]: m.update(c_, x_)
        return m
    full = build(len(applied))
    replay_ok = bool(full.digest() == dec[GATE_SHIFT].digest() and build(len(applied)).digest() == full.digest())
    k0 = 5000; roll_ok = bool(build(k0 + 1).digest() == snaps[WARM + k0])
    return out, replay_ok, roll_ok


def boot(v, rng):
    v = np.asarray(v); n = len(v)
    s = [np.mean(v[rng.integers(0, n, n)]) for _ in range(BOOT)]
    return [float(np.percentile(s, 2.5)), float(np.percentile(s, 97.5))]


if __name__ == '__main__':
    rng = np.random.default_rng(777)
    summary, rep_all, roll_all = {}, True, True
    for arm in ARMS:
        R = []
        for sd in SEEDS:
            o, r1, r2 = run(arm, sd); R.append(o); rep_all &= r1; roll_all &= r2
        M = {k: np.array([r[k] for r in R]) for k in R[0]}
        g = f'dec{GATE_SHIFT}'
        summary[arm] = {'mean_logloss': {k: float(v.mean()) for k, v in M.items()},
                        'dec_minus_cum_ci95': boot(M[g] - M['cum'], rng),
                        'dec_minus_frozen_ci95': boot(M[g] - M['frozen'], rng),
                        'dec_over_cum_ratio': float((M[g] / M['cum']).mean()),
                        'dec_over_window_ratio': float((M[g] / M['window']).mean())}
    gate = {}
    for arm in ['abrupt500', 'abrupt50']:
        s = summary[arm]
        gate[arm] = {'a_dec_beats_cum_ciHigh<0': bool(s['dec_minus_cum_ci95'][1] < 0),
                     'b_dec_beats_frozen_ciHigh<0': bool(s['dec_minus_frozen_ci95'][1] < 0),
                     'c_dec_within_1.02_of_window': bool(s['dec_over_window_ratio'] <= 1.02)}
    gate['d_stationary_dec_over_cum<=1.02'] = bool(summary['stationary']['dec_over_cum_ratio'] <= 1.02)
    gate['e_replay_byte_exact_all_runs'] = bool(rep_all)
    gate['f_rollback_to_snapshot_byte_exact_all_runs'] = bool(roll_all)
    gate['SYMBOLIC_DECAY_ADDS_SOMETHING'] = bool(all(all(gate[a].values()) for a in ['abrupt500', 'abrupt50'])
                                                  and gate['d_stationary_dec_over_cum<=1.02'] and rep_all and roll_all)
    res = {'prereg_sha': H, 'label': 'AI-authored / not human-validated ENGINEERING CHECK (synthetic, not a trial, no N)',
           'seeds': SEEDS, 'summary': summary, 'gate': gate}
    print(json.dumps(res, indent=1)); json.dump(res, open('trader/ledger/res_pl1.json', 'w'), indent=1)
