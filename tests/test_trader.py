"""trader self-tests. AI-authored / not human-validated. Run: python3 tests/test_trader.py"""
import os, sys, random
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "trader"))
import bt, ingest

def flat(n, p=2000000): return [(300 * k, p, p, p, p) for k in range(n)]
ok = 0
def check(name, cond, extra=""):
    global ok
    print(("PASS " if cond else "FAIL ") + name + (" " + str(extra) if extra else ""))
    if not cond: sys.exit(1)
    ok += 1

# 1 exact known-answer, zero cost: long, entry 2000.000, sl 1990.000, 2R tp 2020.000 touched
b = flat(10); b[3] = (900, 2000000, 2021000, 1999000, 2005000)
tr = bt.simulate(b, bt.Scripted(lambda v, i: (1, 1990000, 20) if i == 1 else None), bt.Costs(0, 0), guard=True)
check("known-answer tp 2R zero cost", len(tr) == 1 and tr[0]["pnl"] == 20000 and tr[0]["r_pm"] == 2000 and tr[0]["why"] == "tp", tr[0] if tr else None)
# 2 known-answer short stop, costs 250/50: entry=2000000-50, sl=2010000
b = flat(10); b[3] = (900, 2000000, 2012000, 1999000, 2005000)
tr = bt.simulate(b, bt.Scripted(lambda v, i: (-1, 2010000, 20) if i == 1 else None), bt.Costs(250, 50), guard=True)
t = tr[0]; check("known-answer short stop with costs", t["why"] == "sl" and t["entry"] == 1999950 and t["exit"] == 2010050 and t["pnl"] == -10100, t)
# 3 SL and TP same bar => stop first
b = flat(10); b[3] = (900, 2000000, 2030000, 1980000, 2000000)
tr = bt.simulate(b, bt.Scripted(lambda v, i: (1, 1990000, 10) if i == 1 else None), bt.Costs(0, 0))
check("same-bar SL+TP resolves to stop", tr[0]["why"] == "sl")
# 4 gap through stop fills at open
b = flat(10); b[3] = (900, 1980000, 1981000, 1979000, 1980000)
tr = bt.simulate(b, bt.Scripted(lambda v, i: (1, 1990000, 20) if i == 1 else None), bt.Costs(0, 0))
check("gap through stop fills at open (adverse)", tr[0]["exit"] == 1980000 and tr[0]["pnl"] == -20000, tr[0])
# 5 lookahead guard bites
def peek(v, i): return (1 if v.at(i + 1)[4] > v.at(i + 1)[1] else -1, 0, 10)
try:
    bt.simulate(flat(10), bt.Scripted(peek), bt.Costs(0, 0), guard=True); caught = False
except bt.LookaheadError: caught = True
check("lookahead guard raises on peeking strategy", caught)
# 6 peek strategy wins big with guard OFF on random walk, cost 1x; guarded random entry ~ cost drag
rng = random.Random(7); p = 2000000; b = []
for k in range(20000):
    o = p; c = o + rng.choice((-1, 1)) * rng.randrange(100, 900); h = max(o, c) + rng.randrange(0, 300); l = min(o, c) - rng.randrange(0, 300)
    b.append((300 * k, o, h, l, c)); p = c
def peek2(v, i):
    nb = v.at(i + 1); d = 1 if nb[4] > nb[1] else -1
    return (d, nb[1] - d * 300000, 10)
tr = bt.simulate(b, bt.Scripted(peek2), bt.Costs(250, 50), max_hold=1, guard=False)
mp = sum(t["pnl"] for t in tr) // len(tr); check("peek-ahead strategy (guard off) wins big: mean pnl mills/trade", len(tr) > 5000 and mp > 100, (len(tr), mp))
try:
    bt.simulate(b, bt.Scripted(peek2), bt.Costs(250, 50), max_hold=1, guard=True); caught = False
except bt.LookaheadError: caught = True
check("same peek strategy blocked when guard on", caught)
class Rnd:
    def __init__(self, seed): self.r = random.Random(seed)
    def on_bar(self, v, i):
        if self.r.random() < 0.05:
            d = self.r.choice((1, -1)); c = v.at(i)[4]; return (d, c - d * 3000, 10)
tr = bt.simulate(b, Rnd(3), bt.Costs(250, 50), guard=True)
s = bt.stats(tr); check("random entry (guarded) has negative expectancy at 1x costs", s["n"] > 300 and s["mean_r_pm"] < 0, s)
tr0 = bt.simulate(b, Rnd(3), bt.Costs(0, 0), guard=True); s0 = bt.stats(tr0)
check("random entry with zero cost is near zero (cost is the drag)", abs(s0["mean_r_pm"]) < 150 and s0["mean_r_pm"] > s["mean_r_pm"], (s0["mean_r_pm"], s["mean_r_pm"]))
# 7 determinism
a = bt.simulate(b, Rnd(3), bt.Costs(250, 50)); c = bt.simulate(b, Rnd(3), bt.Costs(250, 50))
check("determinism", a == c)
# 8 swing confirmation: pivot at j is only visible at j+N
bars = flat(20); bars[10] = (3000, 2000000, 2005000, 2000000, 2000000)
sw = bt.Swings(3); seen = None
v = bt.Guarded(bars, True)
for i in range(20):
    v.i = i; sw.update(v, i)
    if sw.hi is not None and seen is None: seen = i
check("swing high confirmed exactly N bars late", seen == 13, seen)
# 9 ingest round trip
check("mills parse exact", ingest.mills("2062.598000") == 2062598 and ingest.mills("0.100000") == 100)

# 10 v2 detectors on hand-built series
def mk(rows): return [(300 * k,) + r for k, r in enumerate(rows)]
base = [(2000000, 2000500, 1999500, 2000000)] * 20
# bullish FVG formed at bar 22 (high[20]=2000500 < low[22]=2002000), retest at bar 24 into gap, close above bottom
rows = list(base) + [(2000000, 2000500, 1999500, 2000200), (2000200, 2004000, 2000200, 2003800), (2003800, 2005000, 2002000, 2004500),
                     (2004500, 2005000, 2003500, 2004000), (2004000, 2004100, 2001500, 2003000)]
bars = mk(rows); f = bt.FVG(5, 20); v = bt.Guarded(bars, True); got = []
for i in range(len(bars)):
    v.i = i; sg = f.on_bar(v, i)
    if sg: got.append((i, sg))
check("FVG bullish retest signal at bar 24, stop at gap bottom", got and got[0][0] == 24 and got[0][1][0] == 1 and got[0][1][1] == 2000500, got[:2])
# sweep: swing high at bar 10 (2005000), confirmed bar 15; bar 18 wicks above and closes back below -> short
rows = [(2000000, 2001000, 1999000, 2000000)] * 20
rows[10] = (2000000, 2005000, 1999500, 2000000)
rows[18] = (2000000, 2006000, 1999500, 2001000)
bars = mk(rows); sw = bt.Sweep(5, 20); v = bt.Guarded(bars, True); got = []
for i in range(len(bars)):
    v.i = i; sg = sw.on_bar(v, i)
    if sg: got.append((i, sg))
check("sweep short at bar 18 (swing high confirmed at 15), stop at sweep high", got and got[0] == (18, (-1, 2006000, 20)), got)
# every v2 strategy refuses to look ahead: guarded run completes on random walk
for S in (bt.FVG(5, 20), bt.Sweep(5, 20), bt.OB(5, 5, 20)):
    tr = bt.simulate(b, S, bt.Costs(250, 50), guard=True)
    check("%s runs under guard (no lookahead), trades=%d" % (type(S).__name__, len(tr)), True)
# 11 FloorWrap widens a tight stop to the floor and leaves a wide one alone
class One:
    def __init__(s, sl): s.sl = sl
    def on_bar(s, v, i): return (1, s.sl, 20) if i == 5 else None
bars = [(300 * k, 2000000, 2000500, 1999500, 2000000) for k in range(30)]
v = bt.Guarded(bars, True); fw = bt.FloorWrap(One(1999900), "mills", 750)
for i in range(6): v.i = i; r = fw.on_bar(v, i)
check("floor widens tight stop (100 -> 750 mills)", r == (1, 1999250, 20), r)
v = bt.Guarded(bars, True); fw = bt.FloorWrap(One(1998000), "mills", 750)
for i in range(6): v.i = i; r = fw.on_bar(v, i)
check("floor leaves wide stop alone", r == (1, 1998000, 20), r)
# 12 harmonic: build bullish Gartley XABC, check D projection and PRZ signal; pivots confirmed N late
import math
def seg(p0, p1, k): return [p0 + (p1 - p0) * t // k for t in range(1, k + 1)]
pts = [2000000, 2000000]
# X low 2000000 (bar ~), A high 2100000, B low 2038200 (B/XA=0.618), C high 2080000, then fall to D = A - .786*XA = 2021400
path = [2010000] * 6 + seg(2010000, 2000000, 6)
for a, bb in ((2000000, 2100000), (2100000, 2038200), (2038200, 2080000), (2080000, 2020000)):
    path += seg(a, bb, 12)
bars = []
for k, pr in enumerate(path):
    bars.append((300 * k, pr, pr + 400, pr - 400, pr))
hm = bt.Harmonic(3, 20, expiry=60, tol=50, names=("gartley",)); v = bt.Guarded(bars, True); sg = None
for i in range(len(bars)):
    v.i = i; r = hm.on_bar(v, i)
    if r and sg is None: sg = (i, r)
hm = bt.Harmonic(3, 20, expiry=200, tol=50, names=("gartley",)); v = bt.Guarded(bars, True); proj = []
for i in range(len(bars)):
    v.i = i; hm.on_bar(v, i)
    for a in hm.act:
        if a[1] not in [q[0] for q in proj]: proj.append((a[1], i))
check("harmonic projects D = A - 0.786*XA once C is confirmed (not earlier)", len(proj) == 1 and abs(proj[0][0] - 2021171) <= 150 and proj[0][1] == 50, proj)  # C pivot at bar 47, known at 47+3
# 13 Elliott3 and Gann1x1: synthetic checks
def seg2(p0, p1, k): return [p0 + (p1 - p0) * t // k for t in range(1, k + 1)]
path = [2010000] * 6 + seg2(2010000, 2000000, 6) + seg2(2000000, 2100000, 12) + seg2(2100000, 2050000, 12) + seg2(2050000, 2110000, 12)
bars = [(300 * k, pr, pr + 400, pr - 400, pr) for k, pr in enumerate(path)]
el = bt.Elliott3(3, 20, 60); v = bt.Guarded(bars, True); got = []
for i in range(len(bars)):
    v.i = i; r = el.on_bar(v, i)
    if r: got.append((i, r))
check("Elliott3 wave-3 long: stop at P2 (2049600), after P2 confirmed", got and got[0][1][0] == 1 and abs(got[0][1][1] - 2049600) <= 10 and got[0][0] > 6 + 6 + 12 + 12, got[:1])
# retrace outside band => no act
path2 = [2010000] * 6 + seg2(2010000, 2000000, 6) + seg2(2000000, 2100000, 12) + seg2(2100000, 2095000, 12) + seg2(2095000, 2110000, 12)
bars2 = [(300 * k, pr, pr + 400, pr - 400, pr) for k, pr in enumerate(path2)]
el = bt.Elliott3(3, 20, 60); v = bt.Guarded(bars2, True); got = []
for i in range(len(bars2)):
    v.i = i; r = el.on_bar(v, i)
    if r: got.append(i)
check("Elliott3 ignores a too-shallow wave 2 (5% retrace)", not got, got)
for S in (bt.Elliott3(5, 20), bt.Gann1x1(100, 20), bt.Harmonic(5, 20)):
    tr = bt.simulate(b, S, bt.Costs(250, 50), guard=True)
    check("%s runs under guard, trades=%d" % (type(S).__name__, len(tr)), True)
print("ALL %d PASS" % ok)
