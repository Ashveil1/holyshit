"""Pre-registered v3 run on DEV only (stop floor + 12h horizon). AI-authored / not human-validated."""
import sys, os, json, hashlib, random
sys.path.insert(0, os.path.dirname(__file__))
import bt, ingest

def configs(P):
    g = P["grid"]; r = g["r_tenths"][0]
    for fk, fv in g["elliott"]["floor"]:
        yield ("elliott", {"floor": "%s%d" % (fk, fv), "r": r}, (lambda fk=fk, fv=fv: bt.FloorWrap(bt.Elliott3(5, r), fk, fv)), r)
    for sc in g["gann"]["scale_mills_per_bar"]:
        for fk, fv in g["gann"]["floor"]:
            yield ("gann", {"scale": sc, "floor": "%s%d" % (fk, fv), "r": r}, (lambda sc=sc, fk=fk, fv=fv: bt.FloorWrap(bt.Gann1x1(sc, r), fk, fv)), r)

DEV = None
P_ = json.loads(open(os.path.join(os.path.dirname(__file__), "prereg_v6.json"), "rb").read())

def one(idx):
    name, cfg, mk, rt = list(configs(P_))[idx]; dev = DEV
    row = {"system": name, "cfg": cfg}; trs = {}
    for mult in (0, 1, 2, 3):
        trs[mult] = bt.simulate(dev, mk(), bt.Costs(250, 50, mult), max_hold=144)
        row["x%d" % mult] = bt.stats(trs[mult])
    base = trs[1]; tr2 = trs[2]
    if not base:
        row["note"] = "no trades"; row["_line"] = "%s %s no trades" % (name, cfg); return row
    q = {}
    for t in tr2: q.setdefault(t["t"] // 86400 // 91, []).append(t["r_pm"])
    qm = [sum(v) // len(v) for v in q.values() if len(v) >= 5]
    row["folds"] = {"n": len(qm), "pos": sum(1 for x in qm if x > 0)}
    row["ci_x2_r_pm"] = bt.block_bootstrap_ci([t["r_pm"] for t in tr2], reps=4000, lo=1, hi=999) if len(tr2) > 10 else None
    risks = [t["risk"] for t in base]
    p = len(base) / len(dev) * (1 + sum(t["hold"] for t in base) / len(base))
    rng = random.Random(4242 + sum(map(ord, name)) + rt); means = []
    class Null:
        def __init__(s): s.r = random.Random(rng.randrange(1 << 30))
        def on_bar(s, v, i):
            if s.r.random() < p:
                d = s.r.choice((1, -1)); c = v.at(i)[4]; return (d, c - d * s.r.choice(risks), rt)
    for _ in range(200):
        means.append(bt.stats(bt.simulate(dev, Null(), bt.Costs(250, 50, 1), max_hold=144)).get("mean_r_pm", 0))
    means.sort()
    row["null_x1_mean_r_pm"] = {"p2.5": means[5], "p50": means[100], "p97.5": means[194]}
    row["beats_null"] = row["x1"]["mean_r_pm"] > means[194]
    row["_line"] = "%s %s n %d meanR pm 0x/1x/2x/3x %s folds+ %s null50/97.5 %d %d beats_null %s" % (name, cfg, row["x1"]["n"], [row["x%d" % m].get("mean_r_pm") for m in range(4)], row["folds"], means[100], means[194], row["beats_null"])
    return row

def main(bars_path, out_json):
    pre = open(os.path.join(os.path.dirname(__file__), "prereg_v6.json"), "rb").read()
    prehash = hashlib.sha256(pre).hexdigest(); P = json.loads(pre)
    assert ingest.sha256_file(bars_path) == P["data"]["bars_sha256"]
    cut = P["split"]["dev_end_unix"]
    dev = [b for b in ingest.read_bars(bars_path) if b[0] < cut]
    print("dev bars", len(dev), "prereg", prehash[:12], flush=True)
    global DEV
    DEV = dev
    import multiprocessing as mp
    with mp.Pool(2) as pool:
        res = pool.map(one, list(range(len(list(configs(P))))), chunksize=1)
    for row in res: print(row.pop("_line"), flush=True)
    print("\nWIN RATE TABLE (dev only; win = net R>0 after costs)")
    print("system cfg             costs     n   win%    PF  avgWinR avgLossR  meanR")
    for x in res:
        for m in (0, 1, 2):
            s_ = x["x%d" % m]
            if s_.get("n", 0) == 0: continue
            pf = s_["pf_x1000"]
            print("%-6s %-14s %dx %6d %5.1f  %s  %+6.2f  %+6.2f  %+6.3f" % (x["system"], json.dumps(x["cfg"]).replace(" ", ""), m, s_["n"], s_["win_pct10"] / 10, ("%.2f" % (pf / 1000)) if pf else " n/a", s_["avg_win_r_pm"] / 1000, s_["avg_loss_r_pm"] / 1000, s_["mean_r_pm"] / 1000))
    json.dump({"prereg_sha256": prehash, "bars_sha256": P["data"]["bars_sha256"], "dev_bars": len(dev), "results": res}, open(out_json, "w"), indent=1)

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
