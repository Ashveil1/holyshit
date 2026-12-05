# Data exposure register (what outcomes have been seen). AI-authored / not human-validated.
A holdout is only independent for rules that were frozen before the data was seen by ANY earlier test. Different features on already-seen dates do not make a clean holdout.

| Data / period | Exposed by | Status |
|---|---|---|
| ETF + FRED multi-asset, 2021-01..2026-11 | v13h (frozen S2 trend) | SPENT for trend-family and for anything asset-class-level on these series |
| BTC/ETH spot, perp, funding 2023-01..2026-10 | v17a holdout | SPENT for BTC/ETH (price, basis, funding). Any new BTC/ETH rule on these dates is EXPLORATORY retrospective, not confirmation. |
| Binance broad crypto, 2017-08..2022-12 | v14, v15, v16 dev | dev only; used up as dev for crypto trend/xs ideas |
| Binance broad crypto and other alt perps 2023+ | not downloaded for broad universe | still unseen, but BTC/ETH are exposed and alts are highly correlated with them, so treat as partially exposed (market regime seen) |
| US market + BAA10Y + VIX 2013..2026 | not yet opened (v17d dev only, 1995-2012; fail) | unseen |
| Ken French daily factors, all years | listed in v17 plan only | unseen except market return series used as the v17d benchmark in dev |

Rule going forward: a result on an exposed period is labelled "exploratory, retrospective". Only data after the last exposed date (live forward data after 2026-11-30) or an unseen asset set counts as independent confirmation. Each new prereg must state which exposure rows it touches.

## Lost work and trial-count conservatism (2026-12-05)
The v22+ work (including the c90191b audit and the v38/v39 numbering) was lost with a workspace wipe and is not recoverable. The ledger ends at N=129, but an advisor's accounting counted 134 and the lost experiments plausibly consumed N=130..136. Conservative rule: treat N=130..136 as spent. The next real-data trial, if one is ever authorised, starts at N=137, not N=130. Synthetic engineering checks (e.g. prereg_s0) never consume N.
