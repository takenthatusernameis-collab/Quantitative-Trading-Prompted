# Paper-Trading Rolling Report

**Generated:** 2026-12-09 22:02:42 UTC
**Last Run Date:** 2026-12-09
**Days Tracked:** 486

## Current State

| Metric | Value |
|---|---|
| Current NAV | $131,189.65 |
| Peak NAV | $139,120.07 |
| Paper Drawdown | -6.56% |
| Total Return | 31.19% |
| Annualized Return | 15.12% |
| Volatility (ann.) | 9.80% |
| Sharpe Ratio (ann.) | 1.5420 |

## Positions Table



## Drift Monitoring

- **low_rolling_sharpe**: {'value': -1.6224904069149568, 'threshold': 0.5, 'date': '2026-12-09', 'persistence_days': 30}
- **regime_persistence_low**: {'value': 4, 'threshold': 5, 'date': '2026-12-09'}

## Enhanced Drift Monitoring

- **Rolling 63-day Sharpe:** -1.6225
- **Rolling 63-day Max DD:** -6.54%
- **Regime Persistence:** 4 days in current regime
- **vol_scale range:** [0.437, 1.000]
- **dd_scale range:** [1.000, 1.000]
- **Turnover (median/p95):** 0.14% / 50.00%

## Performance Tracking

- Go/No-Go Status (after 63 days): READY TO EVALUATE
- Target Sharpe: >= 0.9
- Max DD Threshold: <= 15.00%

## Run History (Recent)

- 2026-12-03: NAV=$131,210.22, Ret=0.24%, Turnover=0.14%
- 2026-12-04: NAV=$131,189.65, Ret=-0.02%, Turnover=52.26%
- 2026-12-07: NAV=$131,189.65, Ret=0.00%, Turnover=0.00%
- 2026-12-08: NAV=$131,189.65, Ret=0.00%, Turnover=0.00%
- 2026-12-09: NAV=$131,189.65, Ret=0.00%, Turnover=0.00%

## Drift Persistence Provenance

- **git_sha:** e3659895e2951c3f593a9b58a7d7f04e33f605fb
- **paper_trading_state_sha256:** 628b4d3a76e60a1851b1041a40f0654686458680f04fbcf2607c79f8be745547
- **paper_trading_config_sha256:** 37a2a654c7f6f41924aba13d986d5aa2dd4072770d1142485d76a92c5e92bd8d
