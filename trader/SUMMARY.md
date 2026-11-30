# hs trader: what was tested and what failed
AI-authored / not human-validated. Paper/backtest only. XAUUSD M5, HistData bid quotes, dev = 2022-2023 (holdout 2024 never opened).
Cost model 1x: spread 250 mills + slip 50 per fill. Cumulative trials N = 106.

| Exp | Systems | Configs | Result |
|---|---|---|---|
| v1 | BOS | 8 | all net negative |
| v2 | FVG, sweep, order block | 12 | all net negative |
| v3 | stop floors, 12h hold | 12 | all net negative (best about -0.03 to -0.12R); 0/12 beat random-entry null |
| v4a | TP 0.3R/0.5R | 16 | win 57-70%, gate 0 passes |
| v4b | TP 0.1R/0.2R | 16 | 8 configs reach win >=80% (83.5-86.3%), all net negative |
| v5 | harmonic Gartley/Bat/Butterfly/Crab | 8 (+5 disclosed exploratory) | insufficient evidence; two slightly positive, CI spans 0, n<300 |
| v6 | Elliott wave-3, Gann 1x1 | 6 | Elliott about -0.01 to -0.02R at 1x; Gann clearly negative |

Gate (pre-registered): win >=80% AND net expectancy >0 at 1x AND bootstrap CI lower bound >0 AND beats null AND >=70% of folds positive. Passes: 0.

Key finding: cost of 0.30 USD is 69% of the median |move| at 5 min, 28% at 30 min, 20% at 60 min, 13% at 2h, 9% at 4h. Win rate is bought one-for-one with smaller average wins.

EURUSD check (frozen v3 grid, 12 configs, 2022-2023, assumed 1.0 pip cost): 12/12 negative, gross also <=0, 0/12 beat null. No generalisation.

Learned models v9 (logistic, LightGBM, triple-barrier 3ATR/2h, purged walk-forward, 7 test folds): no edge; cost-aware cutoffs mostly chose no-trade; traded folds -0.16R/-0.18R at 1x, gross also negative; baselines -0.10 to -0.12R. Gates passed: 0.

Learned models v10 (same, 4h horizon): logistic -0.16R; LightGBM +0.018R at 1x on only n=180 trades, CI spans 0, negative at 1.5x costs; baselines -0.10 to -0.11R. Gates passed: 0.

Learned v11 (LightGBM 4h, 15-min sampling, n=574): -0.043R at 1x, 0/2 trading folds positive; v10's +0.018R did not survive. Closing conclusion: across rules, detectors, a second market and learned models, no cost-surviving edge was found on dev; the 2024 holdout was never opened. Track dormant until Ash redirects.

Laya 0.5 v12 (frozen 0.8B reader features + logistic heads, NOT a gradient fine-tune; 4h triple-barrier, hourly samples): short text n=292 -0.071R at 1x (CI -0.26..+0.10), long text (96 bars) n=450 -0.143R (CI -0.30..+0.01), 0 folds+ of 4; hourly LightGBM baseline n=262 -0.193R. Gates passed: 0. Chart-image variant untested. Heads did not converge at max_iter 300, so numbers vary between runs. N=109, holdout untouched.

Trend v13 (new family, ETF time-series momentum, weekly, risk-scaled, 2001-2020 dev): S1 12-1 and S2 1/3/12m both net Sharpe 0.41 at 1x (long-only 0.42); fail 2 of 7 gates. v13b (same frozen rules on FRED-built instruments 1988-2020): S2 net Sharpe 0.71 (7/7 gates, but long-only is 0.76, alpha +1.9%/yr, beta 0.21), S1 0.47 (6/7). N=113. Holdout still sealed.

Holdout v13h (one shot, frozen S2, 2021-2026): ETF primary net Sharpe -0.22 (0/4 gates), FRED secondary +0.29 (not significant). Not confirmed. Holdout spent. N=114. The dev pass in v13b (1988-2020) did not carry into 2021+.

Not done: PatchTST, Elliott waves 4/5, full Gann, TFEX. Verdicts: trader/ledger/ledger.jsonl.
