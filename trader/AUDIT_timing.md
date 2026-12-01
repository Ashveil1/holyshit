# Timing and execution audit across v13-v21. AI-authored / not human-validated.
Found while reviewing v20 with the design review:
- In the v13-v20 runners "one-day lag" means: weights decided from the close of day t are held for the return of day t+1. That assumes execution at the same close the signal was computed on (market-on-close). It is generous for signals that use the final close, and for VIX (CBOE computes the close at about 4:15pm ET, after the 4pm equity close).
- v20 robustness (post-hoc, not preregistered, res_v20.json): delaying execution one more day moves HARX-targeted Sharpe 0.90 to 0.88, unscaled 0.75 to 0.75, naive21 0.88 to 0.87. Conclusions unchanged.
- v21 (prereg 42cb67fe820f) lags all features one further day and targets days t+2..t+6.
- BAA10Y publication timing and vintage remain unverified (provisional); v17d (credit/VIX) and v21 results using it carry that caveat.
- FRED VIXCLS has blank holiday/missing days that were forward-filled (possible stale values).
