# elliott wave rule check. prereg_ew0.json. AI-authored / not human-validated
# ENGINEERING CHECK: synthetic data only, not a trial, consumes no ledger N. No real market data.
# Fixed code-checkable Elliott impulse rules on zigzag pivots; null models measure how often
# the rules "find" valid impulses in pure noise; a planted-template model measures sensitivity.
import numpy as np, json, hashlib

H = hashlib.sha256(open('trader/prereg_ew0.json','rb').read()).hexdigest()[:12]

# ---- pinned parameters (must match prereg_ew0.json exactly) ----
SIGMA_BAR = 0.01
ALPHA, BETA = 0.08, 0.90
OMEGA = SIGMA_BAR**2 * (1 - ALPHA - BETA)
Z = 0.05                # zigzag reversal threshold in log points
N_BARS = 20000
SEEDS = list(range(20))
TPL_LEN = 500           # planted template length (bars)
TPL_AMP = 0.15          # planted template amplitude (log points, = 3*Z)
TPL_PER_SERIES = 10
TPL_SEG = [100, 60, 140, 60, 140]          # bar lengths of waves 1..5
TPL_RETRACE2, TPL_W3, TPL_RETRACE4, TPL_W5 = 0.618, 1.618, 0.382, 1.0   # wave proportions

def garch_noise(rng, n):
    z = rng.normal(0, 1, n)
    sig2 = np.empty(n); sig2[0] = SIGMA_BAR**2
    r = np.empty(n); r[0] = SIGMA_BAR * z[0]
    for t in range(1, n):
        sig2[t] = OMEGA + ALPHA * r[t-1]**2 + BETA * sig2[t-1]
        r[t] = np.sqrt(sig2[t]) * z[t]
    return r

def template(sign):
    # piecewise-linear 5-wave impulse in log points, length TPL_LEN
    w1 = TPL_AMP; w2 = -TPL_RETRACE2 * w1; w3 = TPL_W3 * w1; w4 = -TPL_RETRACE4 * w3; w5 = TPL_W5 * w1
    segs = [w1, w2, w3, w4, w5]
    out = np.concatenate([np.linspace(0, s, ln, endpoint=False) for s, ln in zip(segs, TPL_SEG)])
    out = np.append(out, sum(segs))
    return sign * np.diff(out, prepend=0.0)[:TPL_LEN]

def zigzag(lp):
    # pinned algorithm: confirm a pivot when price reverses Z log points from the last extreme.
    # While undecided (d==0) track a running high and a running low separately; the first Z
    # reversal from either fixes the initial direction.
    piv = []            # (index, value, kind) kind 'H' high / 'L' low
    d = 0               # +1 seeking high, -1 seeking low, 0 undecided
    hi = lo = lp[0]; hi_i = lo_i = 0
    for i in range(1, len(lp)):
        if d == 0:
            if lp[i] > hi: hi, hi_i = lp[i], i
            if lp[i] < lo: lo, lo_i = lp[i], i
            if hi - lp[i] >= Z:
                piv.append((hi_i, hi, 'H')); d = -1; lo, lo_i = lp[i], i
            elif lp[i] - lo >= Z:
                piv.append((lo_i, lo, 'L')); d = 1; hi, hi_i = lp[i], i
        elif d > 0:
            if lp[i] > hi: hi, hi_i = lp[i], i
            elif hi - lp[i] >= Z:
                piv.append((hi_i, hi, 'H')); d = -1; lo, lo_i = lp[i], i
        else:
            if lp[i] < lo: lo, lo_i = lp[i], i
            elif lp[i] - lo >= Z:
                piv.append((lo_i, lo, 'L')); d = 1; hi, hi_i = lp[i], i
    return piv

def valid_impulse(w):
    # w = 6 consecutive pivots [(i,v,k)...]. Fixed rules, no tuning:
    # R0 impulse shape: alternating, waves 1/3/5 in trend direction, each beyond the last
    # R1 wave 2 does not retrace 100% of wave 1
    # R2 wave 3 is not the shortest of waves 1,3,5
    # R3 wave 4 does not overlap wave 1 territory
    kinds = [p[2] for p in w]
    up = kinds == ['L','H','L','H','L','H']
    dn = kinds == ['H','L','H','L','H','L']
    if not (up or dn):
        return False
    s = 1 if up else -1
    p = [q[1] * s for q in w]          # flip so the impulse is "up"
    if not (p[1] > p[0] and p[3] > p[2] and p[5] > p[4] and p[3] > p[1] and p[5] > p[3]):
        return False                   # R0
    if not p[2] > p[0]:
        return False                   # R1
    l1, l3, l5 = p[1]-p[0], p[3]-p[2], p[5]-p[4]
    if l3 < l1 and l3 < l5:
        return False                   # R2
    if not p[4] > p[1]:
        return False                   # R3
    return True

def scan(lp):
    piv = zigzag(lp)
    wins = [piv[j:j+6] for j in range(len(piv) - 5)]
    ok = [w for w in wins if valid_impulse(w)]
    return piv, wins, ok

rows = []
for model in ['null_gbm', 'null_garch', 'planted_garch']:
    agg = {'pivots': [], 'windows': [], 'valid': [], 'tpl_found': [], 'valid_in_tpl': []}
    for seed in SEEDS:
        rng = np.random.default_rng(200000 + seed)
        if model == 'null_gbm':
            r = rng.normal(0, SIGMA_BAR, N_BARS); tpl_pos = []
        else:
            r = garch_noise(rng, N_BARS); tpl_pos = []
            if model == 'planted_garch':
                # stratified: one template per block, start in [block_lo, block_hi-700], gaps guaranteed
                blocks = np.linspace(0, N_BARS - TPL_LEN - 100, TPL_PER_SERIES + 1)
                starts = sorted(int(rng.integers(blocks[i], blocks[i+1] - 700)) for i in range(TPL_PER_SERIES))
                for st in starts:
                    r[st:st+TPL_LEN] += template(1 if rng.random() < 0.5 else -1)
                    tpl_pos.append((st, st + TPL_LEN))
        lp = np.cumsum(r)
        piv, wins, ok = scan(lp)
        agg['pivots'].append(len(piv)); agg['windows'].append(len(wins)); agg['valid'].append(len(ok))
        if tpl_pos:
            found, in_tpl = 0, 0
            for w in ok:
                i0, i5 = w[0][0], w[5][0]
                hit = any(st - 50 <= i0 and i5 <= en + 50 for st, en in tpl_pos)
                in_tpl += hit
            found = sum(any(st - 50 <= w[0][0] and w[5][0] <= en + 50 for w in ok) for st, en in tpl_pos)
            agg['tpl_found'].append(found); agg['valid_in_tpl'].append(in_tpl)
    row = {'model': model,
           'mean_pivots': float(np.mean(agg['pivots'])),
           'mean_windows': float(np.mean(agg['windows'])),
           'mean_valid_impulses': float(np.mean(agg['valid'])),
           'sd_valid_impulses': float(np.std(agg['valid'], ddof=1)),
           'fraction_windows_valid': float(np.mean(agg['valid']) / max(np.mean(agg['windows']), 1))}
    if model == 'planted_garch':
        row['template_recall'] = float(np.mean(agg['tpl_found']) / TPL_PER_SERIES)
        row['mean_valid_inside_templates'] = float(np.mean(agg['valid_in_tpl']))
        row['mean_valid_outside_templates'] = float(np.mean(agg['valid']) - np.mean(agg['valid_in_tpl']))
    rows.append(row)

null_valid = np.mean([c['mean_valid_impulses'] for c in rows if c['model'] == 'null_gbm'])
planted = [c for c in rows if c['model'] == 'planted_garch'][0]
res = {'prereg_sha': H,
       'label': 'AI-authored / not human-validated ENGINEERING CHECK (synthetic data only, not a trial, no N consumed)',
       'params': {'zigzag_Z': Z, 'bars': N_BARS, 'seeds': SEEDS, 'garch': {'omega': OMEGA, 'alpha': ALPHA, 'beta': BETA},
                  'template': {'len': TPL_LEN, 'amp': TPL_AMP, 'per_series': TPL_PER_SERIES,
                               'seg_bars': TPL_SEG, 'proportions': [TPL_RETRACE2, TPL_W3, TPL_RETRACE4, TPL_W5]}},
       'models': rows,
       'interpretation_rule': ('preregistered: if null models yield valid impulses at >= 20% of the planted '
                               'model rate per series, the rule set has no useful discriminating power as-is'),
       'null_vs_planted': {'null_gbm_valid_per_series': float(null_valid),
                           'planted_valid_per_series': float(planted['mean_valid_impulses']),
                           'ratio': float(null_valid / max(planted['mean_valid_impulses'], 1e-12)),
                           'planted_template_recall': planted['template_recall']}}
print(json.dumps(res, indent=1))
json.dump(res, open('trader/ledger/res_ew0.json', 'w'), indent=1)
