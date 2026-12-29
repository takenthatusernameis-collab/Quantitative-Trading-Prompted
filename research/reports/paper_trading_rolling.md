# Paper-Trading Rolling Report

**Generated:** 2026-12-29 22:00:13 UTC
**Last Run Date:** 2026-12-29
**Days Tracked:** 499

## Current State

| Metric | Value |
|---|---|
| Current NAV | $131,258.21 |
| Peak NAV | $139,120.07 |
| Paper Drawdown | -6.56% |
| Total Return | 31.26% |
| Annualized Return | 14.72% |
| Volatility (ann.) | 9.68% |
| Sharpe Ratio (ann.) | 1.5214 |

## Positions Table



## Drift Monitoring

- **high_turnover**: {'value': 0.5695755926922805, 'threshold': 0.5, 'date': '2026-12-29'}
- **regime_flip**: {'from': 1.0, 'to': 0.0, 'date': '2026-12-29'}
- **low_rolling_sharpe**: {'value': -1.5803548022433118, 'threshold': 0.5, 'date': '2026-12-29', 'persistence_days': 43}
- **regime_persistence_low**: {'value': 1, 'threshold': 5, 'date': '2026-12-29'}

## Enhanced Drift Monitoring

- **Rolling 63-day Sharpe:** -1.5804
- **Rolling 63-day Max DD:** -6.05%
- **Regime Persistence:** 1 days in current regime
- **vol_scale range:** [0.437, 1.000]
- **dd_scale range:** [1.000, 1.000]
- **Turnover (median/p95):** 0.14% / 50.00%

## Performance Tracking

- Go/No-Go Status (after 63 days): READY TO EVALUATE
- Target Sharpe: >= 0.9
- Max DD Threshold: <= 15.00%

## Run History (Recent)

- 2026-12-22: NAV=$131,189.65, Ret=0.00%, Turnover=0.00%
- 2026-12-23: NAV=$131,189.65, Ret=0.00%, Turnover=0.00%
- 2026-12-24: NAV=$131,554.08, Ret=0.28%, Turnover=56.04%
- 2026-12-28: NAV=$131,280.64, Ret=-0.21%, Turnover=0.92%
- 2026-12-29: NAV=$131,258.21, Ret=-0.02%, Turnover=56.96%

## Drift Persistence Provenance

- **git_sha:** 640363b6fac475fbf177b5605f9fe41cfb1fcc11
- **paper_trading_state_sha256:** b720e470269545653de4073727fbf64ee030e6d9262b002ca47324a5224ff7f4
- **paper_trading_config_sha256:** 37a2a654c7f6f41924aba13d986d5aa2dd4072770d1142485d76a92c5e92bd8d
