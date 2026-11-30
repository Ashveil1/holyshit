"""Kaggle: download adjusted daily closes for a FIXED ETF universe, FULL history to latest, for the one-shot holdout. AI-authored / not human-validated."""
import subprocess, hashlib, json
subprocess.run("pip install -q yfinance 2>&1 | tail -1", shell=True)
import yfinance as yf, pandas as pd
U = ["SPY","QQQ","IWM","EFA","EEM","VNQ","XLE","XLF","XLK","XLV","XLU","XLP","XLY","XLI","XLB","TLT","IEF","SHY","LQD","TIP","AGG","GLD","SLV","USO","DBC","UUP","FXE","FXY","FXB","FXA","FXC","EWJ"]
out = {}
for t in U:
    try:
        d = yf.download(t, start="1990-01-01", end=None, auto_adjust=True, progress=False)
        c = d["Close"].squeeze().dropna(); out[t] = c; print(t, len(c), str(c.index[0])[:10], str(c.index[-1])[:10], flush=True)
    except Exception as e: print(t, "ERR", e, flush=True)
df = pd.DataFrame(out); df.to_csv("/kaggle/working/etf_full_adjclose.csv")
print("sha256", hashlib.sha256(open("/kaggle/working/etf_full_adjclose.csv", "rb").read()).hexdigest(), df.shape, flush=True)
