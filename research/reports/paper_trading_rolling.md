# Paper-Trading Rolling Report

**Generated:** 2026-12-30 22:00:07 UTC
**Last Run Date:** 2026-12-30
**Days Tracked:** 500

## Current State

| Metric | Value |
|---|---|
| Current NAV | $131,258.21 |
| Peak NAV | $139,120.07 |
| Paper Drawdown | -6.56% |
| Total Return | 31.26% |
| Annualized Return | 14.69% |
| Volatility (ann.) | 9.67% |
| Sharpe Ratio (ann.) | 1.5197 |

## Positions Table



## Drift Monitoring

- **low_rolling_sharpe**: {'value': -1.5015824982021306, 'threshold': 0.5, 'date': '2026-12-30', 'persistence_days': 44}
- **regime_persistence_low**: {'value': 2, 'threshold': 5, 'date': '2026-12-30'}

## Enhanced Drift Monitoring

- **Rolling 63-day Sharpe:** -1.5016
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

- 2026-12-23: NAV=$131,189.65, Ret=0.00%, Turnover=0.00%
- 2026-12-24: NAV=$131,554.08, Ret=0.28%, Turnover=56.04%
- 2026-12-28: NAV=$131,280.64, Ret=-0.21%, Turnover=0.92%
- 2026-12-29: NAV=$131,258.21, Ret=-0.02%, Turnover=56.96%
- 2026-12-30: NAV=$131,258.21, Ret=0.00%, Turnover=0.00%

## Drift Persistence Provenance

- **git_sha:** b9cfcec4a7b8a9896f9ddfa02728efd9f8c2cbea
- **paper_trading_state_sha256:** 0670a8706597d7c6ff80e8c6b54af845b8690e0e6b84f31fb0a47aa1fd55fc01
- **paper_trading_config_sha256:** 37a2a654c7f6f41924aba13d986d5aa2dd4072770d1142485d76a92c5e92bd8d
