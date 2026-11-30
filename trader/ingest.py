"""HistData M1 ASCII (bid, EST fixed UTC-5) -> integer M5 bars in mills (price*1000). AI-authored / not human-validated."""
import csv, hashlib, json, sys, calendar

EST_TO_UTC = 5 * 3600

def parse_ts(s):
    y, mo, d = int(s[0:4]), int(s[4:6]), int(s[6:8])
    h, mi, se = int(s[9:11]), int(s[11:13]), int(s[13:15])
    return calendar.timegm((y, mo, d, h, mi, se)) + EST_TO_UTC

DEC = 3

def mills(x):
    # exact decimal -> integer mills without float drift
    neg = x.startswith("-")
    a, _, b = x.lstrip("-").partition(".")
    b = (b + "0" * DEC)[:DEC]
    v = int(a) * 10 ** DEC + int(b)
    return -v if neg else v

def load_m1(path):
    rows, bad = [], 0
    with open(path, newline="") as f:
        for line in f:
            p = line.strip().split(";")
            if len(p) != 6:
                bad += 1; continue
            t = parse_ts(p[0]); o, h, l, c = (mills(p[i]) for i in (1, 2, 3, 4))
            if h < max(o, c) or l > min(o, c) or l <= 0:
                bad += 1; continue
            rows.append((t, o, h, l, c))
    return rows, bad

def to_m5(rows, min_minutes=3):
    out, cur, n, dropped, dup, ooo = [], None, 0, 0, 0, 0
    last_t = -1
    for t, o, h, l, c in rows:
        if t == last_t: dup += 1; continue
        if t < last_t: ooo += 1; continue
        last_t = t
        b = t - t % 300
        if cur is None or cur[0] != b:
            if cur is not None:
                if n >= min_minutes: out.append(tuple(cur))
                else: dropped += 1
            cur = [b, o, h, l, c]; n = 1
        else:
            cur[2] = max(cur[2], h); cur[3] = min(cur[3], l); cur[4] = c; n += 1
    if cur is not None:
        if n >= min_minutes: out.append(tuple(cur))
        else: dropped += 1
    return out, {"dropped_sparse_buckets": dropped, "dup": dup, "out_of_order": ooo}

def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for ch in iter(lambda: f.read(1 << 20), b""): h.update(ch)
    return h.hexdigest()

def build(paths, out_txt, manifest_path, symbol="XAUUSD", decimals=3):
    global DEC
    DEC = decimals
    allrows, bad, srcs = [], 0, []
    for p in paths:
        r, b = load_m1(p); allrows += r; bad += b; srcs.append({"file": p.split("/")[-1], "sha256": sha256_file(p), "rows": len(r)})
    allrows.sort()
    bars, info = to_m5(allrows)
    gaps = [(bars[i - 1][0], bars[i][0]) for i in range(1, len(bars)) if bars[i][0] - bars[i - 1][0] > 300 * 12]
    with open(out_txt, "w") as f:
        f.write("#hsbars v1 symbol=%s tf=300 tickunit=%s side=bid tz=UTC src=histdata-ascii-m1 (EST-5 converted)\n" % (symbol, "0." + "0" * (decimals - 1) + "1"))
        for b in bars: f.write("%d %d %d %d %d\n" % b)
    man = {"symbol": symbol, "bars": len(bars), "first_t": bars[0][0], "last_t": bars[-1][0], "bad_rows": bad,
           "agg": info, "gaps_over_1h": len(gaps), "sources": srcs, "bars_sha256": sha256_file(out_txt),
           "note": "single free feed, bid only, spread modeled; personal research only; data not committed"}
    json.dump(man, open(manifest_path, "w"), indent=1)
    return bars, man

def read_bars(path):
    with open(path) as f:
        f.readline()
        return [tuple(int(x) for x in ln.split()) for ln in f]

if __name__ == "__main__":
    out, man = sys.argv[1], sys.argv[2]
    import os
    bars, m = build(sys.argv[3:], out, man, os.environ.get("SYMBOL", "XAUUSD"), int(os.environ.get("DECIMALS", "3")))
    print(json.dumps(m, indent=1))
