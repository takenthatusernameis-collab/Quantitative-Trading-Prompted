# Paper-Trading Rolling Report

**Generated:** 2026-12-28 23:33:45 UTC
**Last Run Date:** 2026-12-28
**Days Tracked:** 498

## Current State

| Metric | Value |
|---|---|
| Current NAV | $131,280.64 |
| Peak NAV | $139,120.07 |
| Paper Drawdown | -6.56% |
| Total Return | 31.28% |
| Annualized Return | 14.77% |
| Volatility (ann.) | 9.69% |
| Sharpe Ratio (ann.) | 1.5242 |

## Positions Table

- SPY: 14.2394%
- QQQ: 14.2394%
- IWM: 14.2394%
- EEM: 14.2394%

## Drift Monitoring

- **low_rolling_sharpe**: {'value': -1.485533503005747, 'threshold': 0.5, 'date': '2026-12-28', 'persistence_days': 42}
- **regime_persistence_low**: {'value': 2, 'threshold': 5, 'date': '2026-12-28'}

## Enhanced Drift Monitoring

- **Rolling 63-day Sharpe:** -1.4855
- **Rolling 63-day Max DD:** -6.05%
- **Regime Persistence:** 2 days in current regime
- **vol_scale range:** [0.437, 1.000]
- **dd_scale range:** [1.000, 1.000]
- **Turnover (median/p95):** 0.13% / 50.00%

## Performance Tracking

- Go/No-Go Status (after 63 days): READY TO EVALUATE
- Target Sharpe: >= 0.9
- Max DD Threshold: <= 15.00%

## Run History (Recent)

- 2026-12-21: NAV=$131,189.65, Ret=0.00%, Turnover=0.00%
- 2026-12-22: NAV=$131,189.65, Ret=0.00%, Turnover=0.00%
- 2026-12-23: NAV=$131,189.65, Ret=0.00%, Turnover=0.00%
- 2026-12-24: NAV=$131,554.08, Ret=0.28%, Turnover=56.04%
- 2026-12-28: NAV=$131,280.64, Ret=-0.21%, Turnover=0.92%

## Drift Persistence Provenance

- **git_sha:** 3cd16adb1318fc1cc0315a37fc94d62239dc26f9
- **paper_trading_state_sha256:** 9ae2e2c07855be6b45ae57666019a65ca245062bb7fb2f93ca46ce15db733cba
- **paper_trading_config_sha256:** 37a2a654c7f6f41924aba13d986d5aa2dd4072770d1142485d76a92c5e92bd8d
