# Audit of v17a funding/basis carry (research check, no trading). AI-authored / not human-validated.

Timing (checked in run_v17a.py)
- ON decision for day t uses F = mean of the last 21 funding prints (3 per day), last print of day t-1, then shift(1). Prints settle 00:00/08:00/16:00 UTC, so day t-1's prints are all known before day t starts. No lookahead. Funding credited on day t is the three prints of day t, earned only while ON (position set at t-1 close).
- Spot and perp returns are close-to-close daily from the same UTC day boundary, so the basis P&L has no timing mismatch, but daily closes smooth intraday basis moves and gaps.

What was represented
- Funding received/paid exactly as published (summed per day), costs 15 bps per toggle per asset (10 spot + 5 perp), margin 1.25x capital (0.25 idle collateral), excess over DTB3 on all capital (so ON days carry a T-bill drag: conservative).
- The strategy toggles only when funding crosses T-bill+3%, so turnover is low.

What was NOT represented (limits conclusions)
- Intraday basis swings, margin calls, liquidation and auto-deleveraging risk; 1.25x capital is too thin for BTC/ETH 20%+ days in 2020-21 and would need more margin or rebalancing; spot/perp notional drift between toggles; USDT depeg risk; exchange/counterparty risk; transfer, withdrawal and borrow costs; slippage beyond 5-10 bps; VIP fee tiers; funding intervals changing; taxes.
- Why dev Sharpe 7.9: 2020-21 funding was very high with near-zero T-bills, daily basis noise is small relative to funding, and the vol is only 1.7%. The shift null's 97.5th pct was 7.3, so the ON/OFF timing added little over simply being mostly ON: the dev "pass" mostly shows a funding premium existed, not timing skill. The premium shrank to +0.4%/yr over T-bills in 2023-2026 holdout with Sharpe -1.8 at 2x costs.
- Correction to earlier report wording: "6/6 gates" overstated evidence; the dev Sharpe must not be read as achievable. The holdout (+0.41%/yr, p 0.25) is the figure that matters and it is not significant.
