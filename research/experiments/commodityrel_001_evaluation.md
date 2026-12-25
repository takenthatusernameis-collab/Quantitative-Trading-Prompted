# Experiment: commodityrel_001 (Cycle 952)

Frozen walk-forward evaluation record for `commodityrel_001`. Config-faithful to `config/commodityrel_001.yaml`; hypothesis at `research/hypotheses/commodityrel_001.md`.

| Field | Value |
|---|---|
| Cycle | 952 |
| Candidate | commodityrel_001 |
| Symbols | GLD, DBC |
| Data gate | PASS |
| Mean OOS Sharpe | 0.587123 |
| Positive fold rate | 0.619048 |
| Pooled OOS trades | 21 |
| Mean excess annual | 1.444639% |
| Bootstrap CI | [-0.000102, 0.000252] |
| Cost drag annual | 0.000009% |
| Gross capture median | nan |
| Fired | ['wf_mean_oos_sharpe', 'benchmark_relative_excess_ci', 'fold_or_trade_gate', 'gross_capture_below_cost_hurdle'] |
| Label | Rejected/Failed |

Pre-registered falsification conditions (all evaluated):
- wf_mean_oos_sharpe: fired=True value=0.5871225186521669
- benchmark_relative_excess_ci: fired=True value=[-0.00010180747957930953, 0.00025181032303743853]
- fold_or_trade_gate: fired=True value={'pos_rate': 0.6190476190476191, 'trades': 21}
- gross_capture_below_cost_hurdle: fired=True value=nan
- expense_ratio_band: fired=False value=[0.004, 0.0085]
