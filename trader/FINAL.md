# hs trader: final summary (as of N=129 trials)
AI-authored / not human-validated. Paper/backtest only. No money, no broker, no execution.

## Protocol
Every experiment had a preregistration file, hashed and committed before the run. The cumulative trial count N is in `ledger/ledger.jsonl`. Holdouts open once, for a frozen rule, and only after a dev pass. "No edge" is an accepted result and no gate was loosened.

## Results
| Exp | What | Result |
|---|---|---|
| v1-v11 | earlier XAUUSD / feature experiments (see ledger) | no cost-surviving edge |
| v12 | frozen 0.8B text reader features + logistic heads (N=109) | no edge: -0.07R / -0.14R, LightGBM baseline -0.19R |
| v13 | ETF trend, dev 2001-2020 | Sharpe 0.41, fails bootstrap and shift null; long-only 0.42 |
| v13b | FRED-universe trend (S2), dev 1988-2020 | Sharpe 0.71, 7/7 dev gates; Sharpe 1.09 pre-2001, 0.47 after |
| v13h | one-shot holdout 2021+, frozen S2 | ETF primary: Sharpe -0.22, 0/4 gates. FRED: +0.29, p 0.22, not significant. NOT CONFIRMED. Holdout spent. |
| v14 | crypto trend BTC+ETH, dev 2018-2022 | Sharpe 1.30 vs long-only 0.68, but fails the shift-null gate (1.51). Holdout sealed. |
| v15 | crypto trend, point-in-time top-10 by volume (355 pairs) | Sharpe 0.57 vs long-only 0.71, fails C2/C3/C4/C6. No edge. Holdout sealed. |

| v16 | market-neutral crypto perps L3/S3, carry and momentum, dev 2020-2022 | carry Sharpe 0.47, momentum 0.64; neither passes (bootstrap p 0.26/0.13, shift/random null, drawdown -50%/-35%). Holdout sealed. N=129. |

| v17a | funding/basis carry BTC+ETH (idea from Claude consult), dev 2020-2022 | dev 6/6 gates, excess Sharpe 7.9 (T-bills ~0 era). Holdout 2023-01..2026-10 opened once: excess +0.4%/yr over T-bills, Sharpe 0.83, p 0.25, negative at 2x costs. NOT CONFIRMED. N=129. |

| v17d | credit-vs-VIX dislocation gate on US market, dev 1995-2012 (Claude idea) | Sharpe 0.78 vs buy-and-hold 0.52 but bootstrap p 0.38; gain all in 1995-2003 (second half diff +0.00). Fails C2. Holdout sealed. N=129. |

| v18 | cross-asset attention net vs per-asset net, 32 ETFs, walk-forward 2009-2020, Kaggle GPU (exploratory) | Sharpe 0.25 vs 0.22 (no cross-asset), shift-null max 0.36, p 0.16, IC 0.026. No edge; relational structure adds nothing. N=129. |
| v19 | masked self-supervised cross-asset encoder (frozen) + linear head, 32 ETFs, 2009-2020, Kaggle GPU (exploratory) | Sharpe -0.14 vs random frozen encoder +0.27; date-permuted-pretrain null max 0.49. No edge; pretraining did not help. N=129. |
| v20 | volatility forecasting (HAR vs HAR+market vol+VIX) and risk-targeted sizing, 32 ETFs, 2009-2020 (exploratory) | A forecast accuracy improves (QLIKE p 0.01, OOS R2 4%->8%). C: HARX-targeted Sharpe 0.90 vs unscaled 0.75 but only +0.02 over naive 21-day vol targeting (post-hoc p 0.33). Preregistered C1 fails. Risk reduction is real but is not alpha. N=129. |
| v21 | tail-risk forecaster (5-day market < -3%), logistic, B1/B2/M ladder, US market 1995-2020 OOS, after design review (exploratory) | M (adds drawdown + credit change) is WORSE than vol+VIX baseline: log-loss diff -0.006, p 0.98; AUC 0.687 vs 0.702. No evidence. Descriptive portfolio not claimed. N=129. |

See AUDIT_timing.md (same-close execution caveat, VIX/BAA10Y timing) and EXPOSURE.md (which periods are spent) and AUDIT_v17a.md (funding-carry audit).

## Money terms
Best dev number, FRED trend, 2.6%/yr at 3.6% vol, is about $26/yr per $1k before tax. Out of sample it was +1.0%/yr (FRED) and -0.7%/yr (ETF). Not a way to make meaningful money on a small account.

## Caveats
S2 was chosen after the v13 ETF miss. The v13 prereg had no Sharpe-vs-long-only gate; this was disclosed and added before the holdout. ETF and crypto sets are survivors; FX and commodity series are spot without carry or roll; the NASDAQ index has no dividends; crypto volume rank is a proxy for market cap. Samples are short, so the Sharpe standard error is large. A fail means no evidence, not proof of no effect.

## Conclusion
No pre-registered strategy has a confirmed, cost-surviving out-of-sample edge. Diversified trend is a weak historical premium, not confirmed on investable instruments since 2021.
