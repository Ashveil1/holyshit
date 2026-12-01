"""Reference event backtester (integer mills). AI-authored / not human-validated.
Prices are BID. Long enters at ask (bid+spread) + slip; short enters at bid - slip.
Stops trigger on the worst side (long: bid low; short: ask=bid+spread high). Both SL and TP in one bar => stop first.
TP limit needs trade-through by 1 mill. Gap beyond stop fills at the open (adverse)."""
import random

class LookaheadError(Exception): pass

class Guarded:
    """Bars view that refuses to show anything after the decision bar."""
    def __init__(self, bars, guard=True): self.b, self.i, self.guard = bars, 0, guard
    def at(self, k):
        if self.guard and k > self.i: raise LookaheadError("bar %d read at decision bar %d" % (k, self.i))
        return self.b[k]

class Costs:
    def __init__(self, spread=250, slip=50, mult=1):
        self.spread, self.slip = spread * mult, slip * mult

def simulate(bars, strat, costs, max_hold=48, guard=True, start=0, end=None):
    """strat.on_bar(view, i) -> None | (dir, sl_level, r_tenths). Decision at close of bar i, fill at open of i+1."""
    end = len(bars) if end is None else end
    view = Guarded(bars, guard); trades = []; i = start; n = end
    while i < n - 2:
        view.i = i
        sig = strat.on_bar(view, i)
        if sig is None: i += 1; continue
        d, sl, rt = sig
        j = i + 1; o = bars[j][1]
        if d > 0: entry = o + costs.spread + costs.slip
        else: entry = o - costs.slip
        risk = (entry - sl) * d
        if risk <= costs.spread + costs.slip:  # stop inside the cost band: reject
            i += 1; continue
        tp = entry + d * risk * rt // 10
        exit_p, exit_j, why = None, None, None
        for k in range(j, min(n, j + max_hold)):
            _, bo, bh, bl, bc = bars[k]
            if d > 0:
                worst = bl; stop_hit = worst <= sl; gap = bo <= sl
                tp_hit = bh >= tp + 1
                if stop_hit:
                    exit_p = (bo if gap else sl) - costs.slip; why = "sl"; exit_j = k; break
                if tp_hit:
                    exit_p = tp; why = "tp"; exit_j = k; break
            else:
                worst = bh + costs.spread; stop_hit = worst >= sl; gap = bo + costs.spread >= sl
                tp_hit = bl + costs.spread <= tp - 1
                if stop_hit:
                    exit_p = (bo + costs.spread if gap else sl) + costs.slip; why = "sl"; exit_j = k; break
                if tp_hit:
                    exit_p = tp; why = "tp"; exit_j = k; break
        if exit_p is None:
            k = min(n, j + max_hold) - 1; exit_j = k; why = "time"
            c = bars[k][4]
            exit_p = (c - costs.slip) if d > 0 else (c + costs.spread + costs.slip)
        pnl = (exit_p - entry) * d
        trades.append({"i": i, "t": bars[j][0], "d": d, "entry": entry, "exit": exit_p, "risk": risk,
                       "pnl": pnl, "r_pm": pnl * 1000 // risk, "why": why, "hold": exit_j - j + 1})
        i = exit_j  # one position at a time; next decision after exit bar closes
        i += 1
    return trades

def stats(trades):
    n = len(trades)
    if n == 0: return {"n": 0}
    r = [t["r_pm"] for t in trades]
    wins = sum(1 for x in r if x > 0)
    gp = sum(x for x in r if x > 0); gl = -sum(x for x in r if x < 0)
    eq = 0; peak = 0; dd = 0
    for x in r:
        eq += x; peak = max(peak, eq); dd = max(dd, peak - eq)
    nl = sum(1 for x in r if x <= 0)
    return {"avg_win_r_pm": (gp // wins) if wins else 0, "avg_loss_r_pm": (-gl // nl) if nl else 0,
            "n": n, "mean_r_pm": sum(r) // n, "win_pct10": wins * 1000 // n, "pf_x1000": (gp * 1000 // gl) if gl else None,
            "max_dd_r_pm": dd, "sl": sum(t["why"] == "sl" for t in trades), "tp": sum(t["why"] == "tp" for t in trades),
            "time": sum(t["why"] == "time" for t in trades)}

def block_bootstrap_ci(r_pm, block=5, reps=2000, seed=12345, lo=25, hi=975):
    rng = random.Random(seed); n = len(r_pm)
    if n < block * 2: return None
    means = []
    for _ in range(reps):
        s = 0; cnt = 0
        while cnt < n:
            st = rng.randrange(0, n - block + 1)
            seg = r_pm[st:st + block]; s += sum(seg); cnt += len(seg)
        means.append(s // cnt)
    means.sort()
    return means[lo * reps // 1000], means[hi * reps // 1000]

# ---- strategies ----
class Swings:
    """Fractal swings, left N right N, strict. A pivot at bar j is known only at bar j+N (confirmation)."""
    def __init__(self, n): self.n = n; self.hi = None; self.lo = None; self.hi_used = None
    def update(self, view, i):
        n = self.n
        j = i - n
        if j - n < 0: return
        h = view.at(j)[2]; l = view.at(j)[3]
        if all(h > view.at(k)[2] for k in range(j - n, j)) and all(h > view.at(k)[2] for k in range(j + 1, i + 1)):
            self.hi = h; self.hi_used = None
        if all(l < view.at(k)[3] for k in range(j - n, j)) and all(l < view.at(k)[3] for k in range(j + 1, i + 1)):
            self.lo = l

class BOS:
    """Break of structure on close beyond last confirmed swing. mode 'cont': trade the break; 'fade': trade against it.
    Stop = opposite confirmed swing (cont) or the break-bar extreme (fade)."""
    def __init__(self, n=5, r_tenths=20, mode="cont"):
        self.s = Swings(n); self.rt = r_tenths; self.mode = mode; self.lo_used = None
    def on_bar(self, view, i):
        self.s.update(view, i)
        c = view.at(i)[4]; s = self.s
        if s.hi is not None and s.hi_used != s.hi and c > s.hi and s.lo is not None and s.lo < c:
            s.hi_used = s.hi
            return (1, s.lo, self.rt) if self.mode == "cont" else (-1, view.at(i)[2], self.rt)
        if s.lo is not None and self.lo_used != s.lo and c < s.lo and s.hi is not None and s.hi > c:
            self.lo_used = s.lo
            return (-1, s.hi, self.rt) if self.mode == "cont" else (1, view.at(i)[3], self.rt)
        return None

class Scripted:
    """Test helper: fixed decisions by bar index."""
    def __init__(self, f): self.f = f
    def on_bar(self, view, i): return self.f(view, i)

# ---- v2 strategies: FVG retest, liquidity sweep, order block retest ----
class ATR:
    """Wilder ATR(14), integer mills, causal (updated once per bar index, in order)."""
    def __init__(self, n=14): self.n = n; self.v = None; self.last = -1; self.buf = []
    def update(self, view, i):
        if i == self.last: return self.v
        self.last = i
        _, o, h, l, c = view.at(i)
        pc = view.at(i - 1)[4] if i > 0 else c
        tr = max(h - l, abs(h - pc), abs(l - pc))
        if self.v is None:
            self.buf.append(tr)
            if len(self.buf) == self.n: self.v = sum(self.buf) // self.n
        else:
            self.v = (self.v * (self.n - 1) + tr) // self.n
        return self.v

class FVG:
    """3-candle gap: bull high[i-2] < low[i]; bear low[i-2] > high[i]; gap >= k_tenths/10 * ATR.
    Signal: first retest within `expiry` bars that enters the gap without closing through it; stop at the far edge."""
    def __init__(self, k_tenths=5, r_tenths=20, expiry=12):
        self.k = k_tenths; self.rt = r_tenths; self.exp = expiry; self.atr = ATR(); self.gaps = []
    def on_bar(self, view, i):
        a = self.atr.update(view, i)
        _, o, h, l, c = view.at(i)
        sig = None; keep = []
        for g in self.gaps:
            d, bot, top, born = g
            if i - born > self.exp: continue
            if d > 0:
                if l < bot: continue                      # gap filled through: dead
                if l <= top and c > bot and sig is None: sig = (1, bot, self.rt); continue
            else:
                if h > top: continue
                if h >= bot and c < top and sig is None: sig = (-1, top, self.rt); continue
            keep.append(g)
        self.gaps = keep
        if i >= 2 and a:
            h2 = view.at(i - 2)[2]; l2 = view.at(i - 2)[3]
            if h2 < l and (l - h2) * 10 >= self.k * a: self.gaps.append((1, h2, l, i))
            elif l2 > h and (l2 - h) * 10 >= self.k * a: self.gaps.append((-1, h, l2, i))
            self.gaps = self.gaps[-5:]
        return sig

class Sweep:
    """Liquidity sweep: wick beyond the last confirmed swing, close back inside on the same bar -> trade the reversal.
    Stop at the sweep extreme. Each swing level used once."""
    def __init__(self, n=5, r_tenths=20): self.s = Swings(n); self.rt = r_tenths; self.hi_used = None; self.lo_used = None
    def on_bar(self, view, i):
        self.s.update(view, i); s = self.s
        _, o, h, l, c = view.at(i)
        if s.hi is not None and s.hi != self.hi_used and h > s.hi and c < s.hi:
            self.hi_used = s.hi; return (-1, h, self.rt)
        if s.lo is not None and s.lo != self.lo_used and l < s.lo and c > s.lo:
            self.lo_used = s.lo; return (1, l, self.rt)
        return None

class OB:
    """Order block: last opposite-close candle (within 10 bars) before a close beyond the last confirmed swing by >= k*ATR.
    Whole candle range is the zone. Signal: first retest within `expiry` bars that enters the zone without piercing the far edge."""
    def __init__(self, n=5, k_tenths=5, r_tenths=20, expiry=24):
        self.s = Swings(n); self.k = k_tenths; self.rt = r_tenths; self.exp = expiry; self.atr = ATR()
        self.zones = []; self.hu = None; self.lu = None
    def _find(self, view, i, want_bear):
        for j in range(i - 1, max(-1, i - 11), -1):
            b = view.at(j)
            if (b[4] < b[1]) == want_bear and b[4] != b[1]: return b[3], b[2]
        return None
    def on_bar(self, view, i):
        a = self.atr.update(view, i); self.s.update(view, i); s = self.s
        _, o, h, l, c = view.at(i)
        sig = None; keep = []
        for z in self.zones:
            d, zl, zh, born = z
            if i - born > self.exp: continue
            if d > 0:
                if l < zl: continue
                if l <= zh and c > zl and sig is None: sig = (1, zl, self.rt); continue
            else:
                if h > zh: continue
                if h >= zl and c < zh and sig is None: sig = (-1, zh, self.rt); continue
            keep.append(z)
        self.zones = keep
        if a:
            if s.hi is not None and s.hi != self.hu and c > s.hi and (c - s.hi) * 10 >= self.k * a:
                self.hu = s.hi; z = self._find(view, i, True)
                if z: self.zones.append((1, z[0], z[1], i))
            if s.lo is not None and s.lo != self.lu and c < s.lo and (s.lo - c) * 10 >= self.k * a:
                self.lu = s.lo; z = self._find(view, i, False)
                if z: self.zones.append((-1, z[0], z[1], i))
            self.zones = self.zones[-5:]
        return sig

class FloorWrap:
    """Stop-floor wrapper (v3): widen the structural stop to at least floor distance from the decision-bar close.
    floor = ("mills", m) fixed, or ("atr10", k10): k10/10 x ATR14 (causal)."""
    def __init__(self, inner, kind, val): self.inner = inner; self.kind = kind; self.val = val; self.atr = ATR()
    def on_bar(self, view, i):
        a = self.atr.update(view, i)
        sig = self.inner.on_bar(view, i)
        if sig is None: return None
        d, sl, rt = sig
        if self.kind == "mills": fd = self.val
        else:
            if not a: return None
            fd = a * self.val // 10
        c = view.at(i)[4]
        if (c - sl) * d < fd: sl = c - d * fd
        return (d, sl, rt)

# ---- v5: harmonic (Gartley/Bat/Butterfly/Crab), PRZ-reversal entry, ratios in integer permille ----
class Pivots:
    """Alternating confirmed fractal pivots [(bar, price, +1 high / -1 low)], known only N bars after the pivot bar."""
    def __init__(self, n): self.n = n; self.p = []
    def update(self, view, i):
        n = self.n; j = i - n
        if j - n < 0: return False
        h = view.at(j)[2]; l = view.at(j)[3]; new = []
        if all(h > view.at(k)[2] for k in range(j - n, j)) and all(h > view.at(k)[2] for k in range(j + 1, i + 1)): new.append((j, h, 1))
        if all(l < view.at(k)[3] for k in range(j - n, j)) and all(l < view.at(k)[3] for k in range(j + 1, i + 1)): new.append((j, l, -1))
        ch = False
        for q in new:
            if self.p and self.p[-1][2] == q[2]:
                if (q[2] > 0 and q[1] > self.p[-1][1]) or (q[2] < 0 and q[1] < self.p[-1][1]): self.p[-1] = q; ch = True
            else: self.p.append(q); ch = True
        self.p = self.p[-8:]
        return ch

# name: (B/XA permille range, D/XA permille target)
HARM = {"gartley": ((568, 668), 786), "bat": ((382, 500), 886), "butterfly": ((736, 836), 1270), "crab": ((382, 618), 1618)}

class Harmonic:
    """After pivots X,A,B,C are confirmed and B/XA fits a pattern, project D = A -/+ ratio*XA. Wait up to `expiry` bars
    for price to trade through D within tolerance (tol permille of XA) and close back on the reversal side; trade the reversal.
    Stop = D minus/plus tol*XA beyond D (floor-widened elsewhere). One pattern per XABC."""
    def __init__(self, n=5, r_tenths=20, expiry=60, tol=50, names=("gartley", "bat", "butterfly", "crab")):
        self.pv = Pivots(n); self.rt = r_tenths; self.exp = expiry; self.tol = tol; self.names = names; self.act = []; self.seen = set()
    def on_bar(self, view, i):
        ch = self.pv.update(view, i); p = self.pv.p
        _, o, h, l, c = view.at(i)
        sig = None; keep = []
        for a in self.act:
            d, dl, xa, born = a
            if i - born > self.exp: continue
            if d > 0:
                if l < dl - self.tol * xa // 1000 * 3: continue       # ran far through D: pattern failed
                if l <= dl + self.tol * xa // 1000 and c > dl and sig is None: sig = (1, min(l, dl) - self.tol * xa // 1000, self.rt); continue
            else:
                if h > dl + self.tol * xa // 1000 * 3: continue
                if h >= dl - self.tol * xa // 1000 and c < dl and sig is None: sig = (-1, max(h, dl) + self.tol * xa // 1000, self.rt); continue
            keep.append(a)
        self.act = keep
        if ch and len(p) >= 4:
            X, A, B, C = p[-4:]
            key = (X[0], A[0], B[0], C[0])
            if key not in self.seen and C[0] == i - self.pv.n:      # C just confirmed
                self.seen.add(key)
                xa = abs(A[1] - X[1])
                if xa > 0 and A[2] != X[2]:
                    bxa = abs(A[1] - B[1]) * 1000 // xa           # B retrace of XA (permille)
                    # bullish: X low, A high, B low (above X), C high (below A)
                    if X[2] < 0 and B[1] > X[1] and C[1] < A[1] and C[1] > B[1]: d = 1
                    elif X[2] > 0 and B[1] < X[1] and C[1] > A[1] and C[1] < B[1]: d = -1
                    else: d = 0
                    if d:
                        for nm in self.names:
                            (lo, hi), dr = HARM[nm]
                            if lo <= bxa <= hi:
                                dl = A[1] - d * dr * xa // 1000
                                if (d > 0 and dl < C[1]) or (d < 0 and dl > C[1]): self.act.append((d, dl, xa, i))
                                break
            self.act = self.act[-4:]
        return sig

# ---- v6: Elliott wave-3 entry (hard rules) and Gann 1x1 angle support/resistance ----
class Elliott3:
    """Frozen finite-state definition. Pivots N=5. After P0,P1,P2 (alternating, confirmed): bullish if P0 low, P1 high, P2 low with
    P2 > P0 (hard rule: wave 2 never beyond the start) and wave-2 retrace of wave 1 in [382, 786] permille. Signal = first close above P1
    within `expiry` bars (wave-3 start); stop = P2. Bearish mirrored. Waves 4/5 and counts are NOT used (ambiguous)."""
    def __init__(self, n=5, r_tenths=20, expiry=60):
        self.pv = Pivots(n); self.rt = r_tenths; self.exp = expiry; self.act = []; self.seen = set()
    def on_bar(self, view, i):
        ch = self.pv.update(view, i); p = self.pv.p
        _, o, h, l, c = view.at(i); sig = None; keep = []
        for a in self.act:
            d, lvl, sl, born = a
            if i - born > self.exp: continue
            if d > 0:
                if l < sl: continue
                if c > lvl and sig is None: sig = (1, sl, self.rt); continue
            else:
                if h > sl: continue
                if c < lvl and sig is None: sig = (-1, sl, self.rt); continue
            keep.append(a)
        self.act = keep
        if ch and len(p) >= 3:
            P0, P1, P2 = p[-3:]; key = (P0[0], P1[0], P2[0])
            if key not in self.seen and P2[0] == i - self.pv.n:
                self.seen.add(key); w1 = abs(P1[1] - P0[1])
                if w1 > 0 and P0[2] != P1[2]:
                    ret = abs(P1[1] - P2[1]) * 1000 // w1
                    if 382 <= ret <= 786:
                        if P0[2] < 0 and P2[1] > P0[1]: self.act.append((1, P1[1], P2[1], i))
                        elif P0[2] > 0 and P2[1] < P0[1]: self.act.append((-1, P1[1], P2[1], i))
            self.act = self.act[-3:]
        return sig

class Gann1x1:
    """Gann 1x1 line: from the last confirmed swing low the support line rises `scale` mills per M5 bar (fixed scale, declared);
    from the last confirmed swing high the resistance line falls `scale` mills per bar. Signal: bar touches the line from the
    trend side and closes back on the right side (long at support, short at resistance), line valid for `expiry` bars after the anchor.
    Stop = line -/+ 0 (floor-widened elsewhere)."""
    def __init__(self, scale=100, r_tenths=20, expiry=144, n=5):
        self.pv = Pivots(n); self.sc = scale; self.rt = r_tenths; self.exp = expiry; self.lo = None; self.hi = None
    def on_bar(self, view, i):
        self.pv.update(view, i)
        for q in self.pv.p[-2:]:
            if q[2] < 0: self.lo = q
            else: self.hi = q
        _, o, h, l, c = view.at(i)
        if self.lo and i - self.lo[0] <= self.exp:
            line = self.lo[1] + self.sc * (i - self.lo[0])
            if o > line and l <= line and c > line: return (1, line - 1, self.rt)
        if self.hi and i - self.hi[0] <= self.exp:
            line = self.hi[1] - self.sc * (i - self.hi[0])
            if o < line and h >= line and c < line: return (-1, line + 1, self.rt)
        return None
