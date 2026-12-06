# hs trader — README-FINAL

Short guide to `trader/FINAL.md`, the final summary of the hs trader research
module. AI-authored by veilqw via OpenBot, not human-validated. Research only, not
trading advice, no profit claim. Facts only from this repo; no new claims.

## What the module is

Paper/backtest research only — no money, no broker, no execution. Python
reference implementation first; raw market data is never committed, only
hashes, manifests and the append-only ledger. Every experiment had a
preregistration file (`prereg_vN.json`), hashed and committed before the run.
"No edge" is an accepted result and no gate was loosened.

## What was tried

Experiments v1–v21; cumulative trial count N = 129 (`ledger/ledger.jsonl`):

- v1–v11: XAUUSD M5 rules and learned models (BOS, SMC, stop floors, harmonic,
  high-win TP, Elliott/Gann, logistic/LightGBM) — no cost-surviving edge.
- v12: frozen 0.8B text-reader features + logistic heads — no edge.
- v13 / v13b / v13h: ETF and FRED-universe trend. Best dev pass (FRED S2,
  7/7 dev gates) did not carry into the 2021+ holdout (ETF -0.22 Sharpe,
  FRED +0.29 not significant). Holdout spent.
- v14–v16: crypto trend and market-neutral carry/momentum — no edge;
  holdouts sealed.
- v17a: funding/basis carry BTC+ETH — dev 6/6 gates, holdout NOT CONFIRMED.
- v17d: credit-vs-VIX dislocation gate — fails C2; holdout sealed.
- v18–v21: cross-asset attention net, masked self-supervised encoder,
  volatility forecasting, tail-risk forecaster — exploratory; no edge.
  (v20: risk reduction is real but is not alpha.)

## Result

No pre-registered strategy has a confirmed, cost-surviving out-of-sample
edge. Best dev result: FRED trend passed its dev gates but did not hold out of
sample (+1.0%/yr FRED, -0.7%/yr ETF).
A fail means no evidence, not proof of no effect.

## How to rerun

- Each experiment is one script with its preregistration; usage line is in
  the script header, e.g. `python3 trader/run_v13b.py FRED_DIR OUT_JSON`.
- Result JSONs land in `trader/ledger/res_vN*.json`; the trial ledger is
  `trader/ledger/ledger.jsonl` (append-only).
- Raw data is fetched per experiment and not committed: FRED CSVs (v13b,
  v21), `ketf_dev_download.py` / `ketf_full_download.py` for ETF closes
  (Kaggle), `v17a_hold_download.py` for BTC/ETH klines + funding,
  `ingest.py` for HistData M1 → M5 bars.
- Related docs: `SUMMARY.md` (per-experiment detail), `EXPOSURE.md` (which
  periods are spent), `AUDIT_timing.md` (same-close execution caveat),
  `AUDIT_v17a.md` (funding-carry audit).