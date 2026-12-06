# PSR Continuation Horizon (Cycle 865)

Read-only, canonical convention (arithmetic annualized, rf=0).
Point-in-time snapshot as of 2026-12-06T05:26:56Z; baseline n=479 reflects current state cumulative_returns.
Baseline n=479, mean=0.00057216, std=0.006221, sharpe=1.460083, psr=0.524130, se=0.698640.

| r_future | N | n_total | sharpe | se | psr |
|---|---|---|---|---|---|
| 0.00066578 | 0 | 479 | 1.460083 | 0.698640 | 0.524130 |
| 0.00066578 | 30 | 509 | 1.519710 | 0.692072 | 0.558534 |
| 0.00066578 | 63 | 542 | 1.582846 | 0.680238 | 0.595854 |
| 0.00066578 | 126 | 605 | 1.697167 | 0.642427 | 0.668169 |
| 0.00066578 | 252 | 731 | 1.906071 | 0.607938 | 0.789059 |
| 0.00066578 | 504 | 983 | 2.268194 | 0.582741 | 0.927759 |
| 0.00097217 | 0 | 479 | 1.460083 | 0.698640 | 0.524130 |
| 0.00097217 | 30 | 509 | 1.567036 | 0.694734 | 0.585042 |
| 0.00097217 | 63 | 542 | 1.679148 | 0.687591 | 0.648062 |
| 0.00097217 | 126 | 605 | 1.879440 | 0.664482 | 0.756390 |
| 0.00097217 | 252 | 731 | 2.237640 | 0.653831 | 0.895061 |
| 0.00097217 | 504 | 983 | 2.839893 | 0.667115 | 0.983485 |

- r_future=0.00066578: min N in grid with PSR>=0.95: None
- r_future=0.00097217: min N in grid with PSR>=0.95: 504

SE decline alone cannot reach PSR>=0.95 at current observed Sharpe 1.460083 vs target-scale 1.4178. Observed sharpe on canonical scale vs sr_target 1.4178; if observed < target-scale the asymptotic PSR at SE->0 approaches 0, if observed > target-scale it approaches 1. Here observed 1.460083 vs 1.4178, so as SE->0 PSR->1; but SE floor is not reachable at plausible N (see grid).

Gate interactions: rolling 63d sharpe and max DD remain separate promotion gates; continuation at record mean does not address trailing-63-session underperformance documented in Cycle 862.
