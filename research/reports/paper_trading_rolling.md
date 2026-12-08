# Paper-Trading Rolling Report

**Generated:** 2026-12-08 22:02:14 UTC
**Last Run Date:** 2026-12-08
**Days Tracked:** 485

## Current State

| Metric | Value |
|---|---|
| Current NAV | $131,189.65 |
| Peak NAV | $139,120.07 |
| Paper Drawdown | -6.56% |
| Total Return | 31.19% |
| Annualized Return | 15.15% |
| Volatility (ann.) | 9.81% |
| Sharpe Ratio (ann.) | 1.5439 |

## Positions Table



## Drift Monitoring

- **low_rolling_sharpe**: {'value': -1.8940778375383744, 'threshold': 0.5, 'date': '2026-12-08', 'persistence_days': 29}
- **regime_persistence_low**: {'value': 3, 'threshold': 5, 'date': '2026-12-08'}

## Enhanced Drift Monitoring

- **Rolling 63-day Sharpe:** -1.8941
- **Rolling 63-day Max DD:** -6.54%
- **Regime Persistence:** 3 days in current regime
- **vol_scale range:** [0.437, 1.000]
- **dd_scale range:** [1.000, 1.000]
- **Turnover (median/p95):** 0.14% / 50.00%

## Performance Tracking

- Go/No-Go Status (after 63 days): READY TO EVALUATE
- Target Sharpe: >= 0.9
- Max DD Threshold: <= 15.00%

## Run History (Recent)

- 2026-12-02: NAV=$130,899.19, Ret=-0.11%, Turnover=0.15%
- 2026-12-03: NAV=$131,210.22, Ret=0.24%, Turnover=0.14%
- 2026-12-04: NAV=$131,189.65, Ret=-0.02%, Turnover=52.26%
- 2026-12-07: NAV=$131,189.65, Ret=0.00%, Turnover=0.00%
- 2026-12-08: NAV=$131,189.65, Ret=0.00%, Turnover=0.00%

## Drift Persistence Provenance

- **git_sha:** d18d705cb7c690f8221e0e335b7a9427095e06ac
- **paper_trading_state_sha256:** 24cc0ea0330130d16b754861296390521c9b18b38cb16173be8ee3e930a491d8
- **paper_trading_config_sha256:** 37a2a654c7f6f41924aba13d986d5aa2dd4072770d1142485d76a92c5e92bd8d
