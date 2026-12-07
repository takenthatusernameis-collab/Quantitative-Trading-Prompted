# Paper-Trading Rolling Report

**Generated:** 2026-12-07 22:47:11 UTC
**Last Run Date:** 2026-12-02
**Days Tracked:** 481

## Current State

| Metric | Value |
|---|---|
| Current NAV | $130,899.19 |
| Peak NAV | $139,120.07 |
| Paper Drawdown | -6.56% |
| Total Return | 30.90% |
| Annualized Return | 15.15% |
| Volatility (ann.) | 9.85% |
| Sharpe Ratio (ann.) | 1.5378 |

## Positions Table

- SPY: 13.0302%
- QQQ: 13.0302%
- IWM: 13.0302%
- EEM: 13.0302%

## Drift Monitoring

- **low_rolling_sharpe**: {'value': -1.8537427215818283, 'threshold': 0.5, 'date': '2026-12-02', 'persistence_days': 25}
- **regime_persistence_low**: {'value': 2, 'threshold': 5, 'date': '2026-12-02'}

## Enhanced Drift Monitoring

- **Rolling 63-day Sharpe:** -1.8537
- **Rolling 63-day Max DD:** -6.54%
- **Regime Persistence:** 2 days in current regime
- **vol_scale range:** [0.437, 1.000]
- **dd_scale range:** [1.000, 1.000]
- **Turnover (median/p95):** 0.14% / 50.00%

## Performance Tracking

- Go/No-Go Status (after 63 days): READY TO EVALUATE
- Target Sharpe: >= 0.9
- Max DD Threshold: <= 15.00%

## Run History (Recent)

- 2026-11-25: NAV=$130,307.21, Ret=0.00%, Turnover=0.00%
- 2026-11-27: NAV=$130,307.21, Ret=0.00%, Turnover=0.00%
- 2026-11-30: NAV=$130,307.21, Ret=0.00%, Turnover=0.00%
- 2026-12-01: NAV=$131,039.34, Ret=0.56%, Turnover=51.97%
- 2026-12-02: NAV=$130,899.19, Ret=-0.11%, Turnover=0.15%
