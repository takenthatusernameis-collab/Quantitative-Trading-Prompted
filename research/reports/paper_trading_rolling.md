# Paper-Trading Rolling Report

**Generated:** 2026-12-24 22:00:09 UTC
**Last Run Date:** 2026-12-24
**Days Tracked:** 497

## Current State

| Metric | Value |
|---|---|
| Current NAV | $131,554.08 |
| Peak NAV | $139,120.07 |
| Paper Drawdown | -6.56% |
| Total Return | 31.55% |
| Annualized Return | 14.92% |
| Volatility (ann.) | 9.70% |
| Sharpe Ratio (ann.) | 1.5388 |

## Positions Table

- SPY: 14.0098%
- QQQ: 14.0098%
- IWM: 14.0098%
- EEM: 14.0098%

## Drift Monitoring

- **high_turnover**: {'value': 0.5603937358104311, 'threshold': 0.5, 'date': '2026-12-24'}
- **regime_flip**: {'from': 0.0, 'to': 1.0, 'date': '2026-12-24'}
- **low_rolling_sharpe**: {'value': -1.7770979632252577, 'threshold': 0.5, 'date': '2026-12-24', 'persistence_days': 41}
- **regime_persistence_low**: {'value': 1, 'threshold': 5, 'date': '2026-12-24'}

## Enhanced Drift Monitoring

- **Rolling 63-day Sharpe:** -1.7771
- **Rolling 63-day Max DD:** -6.05%
- **Regime Persistence:** 1 days in current regime
- **vol_scale range:** [0.437, 1.000]
- **dd_scale range:** [1.000, 1.000]
- **Turnover (median/p95):** 0.13% / 50.00%

## Performance Tracking

- Go/No-Go Status (after 63 days): READY TO EVALUATE
- Target Sharpe: >= 0.9
- Max DD Threshold: <= 15.00%

## Run History (Recent)

- 2026-12-18: NAV=$131,189.65, Ret=0.00%, Turnover=0.00%
- 2026-12-21: NAV=$131,189.65, Ret=0.00%, Turnover=0.00%
- 2026-12-22: NAV=$131,189.65, Ret=0.00%, Turnover=0.00%
- 2026-12-23: NAV=$131,189.65, Ret=0.00%, Turnover=0.00%
- 2026-12-24: NAV=$131,554.08, Ret=0.28%, Turnover=56.04%

## Drift Persistence Provenance

- **git_sha:** 73893e007f28e9a7c37ca83f32e606d493cd963f
- **paper_trading_state_sha256:** 4867fdba500c5f215c6f83d9b765ea5a1718b6da2d445307b0551e0b138c1601
- **paper_trading_config_sha256:** 37a2a654c7f6f41924aba13d986d5aa2dd4072770d1142485d76a92c5e92bd8d
