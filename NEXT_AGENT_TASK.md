# NEXT_AGENT_TASK.md

## Context
No S&P 500 cross-sectional price panel is available in the repository; `research/data/` contains no dataset matching the 40-ticker, 14,560-row, 1990-2024 description. Implementation of the cross-sectional momentum baseline is blocked until real data is acquired.

## Objective
Acquire raw daily adjusted-close prices for a 40-ticker S&P 500 universe (1990-2024) and persist them under `data/raw/sp500/` with provenance and integrity metadata, so the baseline momentum backtest can run.

## Acceptance Criteria
1. A script `research/collect_sp500_prices.py` fetches daily adjusted close for at least 40 S&P 500 tickers, 1990-2024, via yfinance or an equivalent free source.
2. Output saved to `data/raw/sp500/prices.parquet` plus `data/raw/sp500/manifest.json` with source, dates, counts, hashes.
3. No NaN-heavy columns; basic integrity checks (>1000 rows/ticker, no all-null).
4. Tests in `tests/test_collect_sp500_prices.py` pass.
5. `NEXT_AGENT_TASK.md` updated with the narrow momentum baseline task.

## Scope Boundaries
- No alpha analysis or backtest yet.
- No added dependencies.
- No fabricated data.
EOF