# Experiment: commodityrel_001 (Cycle 952)

Frozen walk-forward evaluation record for `commodityrel_001`. Config-faithful to `config/commodityrel_001.yaml`; hypothesis at `research/hypotheses/commodityrel_001.md`.

| Field | Value |
|---|---|
| Cycle | 952 |
| Candidate | commodityrel_001 |
| Symbols | GLD, DBC |
| Data gate | PASS |
| Mean OOS Sharpe | 0.582490 |
| Positive fold rate | 0.619048 |
| Pooled OOS trades | 21 |
| Mean excess annual | 1.354825% |
| Bootstrap CI | [-0.000104, 0.000249] |
| Cost drag annual | 0.087483% |
| Relative-spread volatility (annualized) | 0.204798 |
| Gross capture median | 0.459105 (236 observations) |
| Cost hurdle fraction (drag / spread vol) | 0.004272 |
| Fired | ['wf_mean_oos_sharpe', 'benchmark_relative_excess_ci', 'fold_or_trade_gate'] |
| Label | Rejected/Failed |

Pre-registered falsification conditions (all evaluated):
- wf_mean_oos_sharpe: fired=True value=0.5824900176835193
- benchmark_relative_excess_ci: fired=True value=[-0.00010434511773087539, 0.00024856811285166026]
- fold_or_trade_gate: fired=True value={'pos_rate': 0.6190476190476191, 'trades': 21}
- gross_capture_below_cost_hurdle: fired=False value=0.4591051318245795
- expense_ratio_band: fired=False value=[0.004, 0.0085]
