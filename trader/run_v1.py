"""Pre-registered run on DEV only. AI-authored / not human-validated."""
import sys, os, json, hashlib, random, itertools, time
sys.path.insert(0, os.path.dirname(__file__))
import bt, ingest

def main(bars_path, out_json):
    pre = open(os.path.join(os.path.dirname(__file__), "prereg_v1.json"), "rb").read()
    prehash = hashlib.sha256(pre).hexdigest(); P = json.loads(pre)
    assert ingest.sha256_file(bars_path) == P["data"]["bars_sha256"], "bars hash differs from prereg"
    cut = P["split"]["dev_end_unix"]
    allb = ingest.read_bars(bars_path)
    dev = [b for b in allb if b[0] < cut]            # holdout is never passed on
    del allb
    print("dev bars", len(dev), "prereg", prehash[:12])
    res = []
    for n, mode, rt in itertools.product(P["systems"]["bos"]["swing_n"], P["systems"]["bos"]["mode"], P["systems"]["bos"]["r_tenths"]):
        row = {"cfg": {"n": n, "mode": mode, "r_tenths": rt}}
        base = None
        for mult in (0, 1, 2, 3):
            tr = bt.simulate(dev, bt.BOS(n, rt, mode), bt.Costs(250, 50, mult), max_hold=48)
            row["x%d" % mult] = bt.stats(tr)
            if mult == 1: base = tr
            if mult == 2: tr2 = tr
        # folds: calendar quarters on x2 costs
        q = {}
        for t in tr2: q.setdefault((t["t"] // 86400 // 91), []).append(t["r_pm"])
        qm = [sum(v) // len(v) for v in q.values() if len(v) >= 5]
        row["folds"] = {"n": len(qm), "pos": sum(1 for x in qm if x > 0)}
        row["ci_x2_r_pm"] = bt.block_bootstrap_ci([t["r_pm"] for t in tr2], reps=4000, lo=3, hi=997)
        # null at 1x costs
        risks = [t["risk"] for t in base]
        p = max(1, len(base)) / (len(dev) / 1.0) * (1 + sum(t["hold"] for t in base) / max(1, len(base)))
        rng = random.Random(777 + n * 10 + rt); means = []
        class Null:
            def __init__(s): s.r = random.Random(rng.randrange(1 << 30))
            def on_bar(s, v, i):
                if s.r.random() < p:
                    d = s.r.choice((1, -1)); c = v.at(i)[4]; return (d, c - d * s.r.choice(risks), rt)
        for _ in range(200):
            nt = bt.simulate(dev, Null(), bt.Costs(250, 50, 1), max_hold=48)
            means.append(bt.stats(nt).get("mean_r_pm", 0))
        means.sort()
        row["null_x1_mean_r_pm"] = {"p2.5": means[5], "p50": means[100], "p97.5": means[194]}
        row["beats_null"] = row["x1"].get("mean_r_pm", -10**9) > means[194]
        res.append(row)
        print(row["cfg"], "n", row["x1"].get("n"), "meanR/1000 @0x,1x,2x,3x:", [row["x%d" % m].get("mean_r_pm") for m in (0, 1, 2, 3)],
              "folds+", row["folds"], "null50/97.5", means[100], means[194], "beats_null", row["beats_null"])
    print("\nWIN RATE TABLE (dev 2022-2023 only; win = net R>0 after costs; R in permille of initial risk)")
    print("cfg                 costs   n    win%   PF    avgWinR avgLossR meanR")
    for x in res:
        c = x["cfg"]
        for m in (0, 1, 2):
            s_ = x["x%d" % m]; pf = s_["pf_x1000"]
            print("N%d %-4s TP%.1fR     %dx  %5d  %5.1f  %s  %+6.2f  %+6.2f  %+6.3f" % (c["n"], c["mode"], c["r_tenths"] / 10, m, s_["n"], s_["win_pct10"] / 10,
                  ("%.2f" % (pf / 1000)) if pf else " n/a", s_["avg_win_r_pm"] / 1000, s_["avg_loss_r_pm"] / 1000, s_["mean_r_pm"] / 1000))
    json.dump({"prereg_sha256": prehash, "bars_sha256": P["data"]["bars_sha256"], "dev_bars": len(dev), "results": res}, open(out_json, "w"), indent=1)

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
