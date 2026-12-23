"""Regression tests for parameter-plateau (perturbation) analysis.

The perturbation set around a baseline strategy configuration is only a
meaningful factorial design when the *unperturbed* baseline is itself present
in the results. Without it the markdown formatter has no row to anchor the
"within +/-10% of baseline" stability statistic, and it silently drops both
the baseline row and the whole stability paragraph.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd
import pytest

import src.evaluation.statistics as stats_mod
from src.evaluation.statistics import (
    _evaluate_config,
    format_plateau_markdown,
    parameter_perturbation,
)
from src.evaluation.utils import fetch_close_prices

SYMBOLS = ["SPY", "QQQ", "IWM", "TLT", "GLD", "EFA", "EEM"]
BASELINE = (252, 21, 0.5)


def _close() -> pd.DataFrame:
    return fetch_close_prices(SYMBOLS, "2000-01-01", "2026-10-14")


def test_baseline_is_present_in_perturbation_results() -> None:
    df = parameter_perturbation(_close(), baseline=BASELINE)
    baseline_mask = (
        (df.index.get_level_values("lookback") == BASELINE[0])
        & (df.index.get_level_values("skip") == BASELINE[1])
        & (df.index.get_level_values("top_fraction") == BASELINE[2])
    )
    assert baseline_mask.any(), "baseline configuration must appear in perturbation results"
    assert df.loc[baseline_mask, "label"].iloc[0] == "baseline"


def test_baseline_row_is_rendered_in_markdown() -> None:
    df = parameter_perturbation(_close(), baseline=BASELINE)
    out = format_plateau_markdown(df, baseline=BASELINE)
    assert "**Baseline (train, val, test Sharpe):**" in out, (
        "markdown must render the baseline row"
    )


def test_stability_paragraph_is_rendered_when_baseline_present() -> None:
    df = parameter_perturbation(_close(), baseline=BASELINE)
    out = format_plateau_markdown(df, baseline=BASELINE)
    assert "**Stability:**" in out, (
        "markdown must render the stability paragraph anchored on the baseline"
    )


def test_evaluate_config_matches_baseline_perturbation_row() -> None:
    """_evaluate_config must reproduce the baseline row produced by
    parameter_perturbation, so the extracted helper is not a second,
    divergent implementation."""
    close = _close()
    df = parameter_perturbation(close, baseline=BASELINE)
    baseline_mask = (
        (df.index.get_level_values("lookback") == BASELINE[0])
        & (df.index.get_level_values("skip") == BASELINE[1])
        & (df.index.get_level_values("top_fraction") == BASELINE[2])
    )
    baseline_row = df.loc[baseline_mask].iloc[0]

    from src.evaluation.utils import get_cost_params

    commission_bps, slippage_bps = get_cost_params()
    cost = commission_bps + slippage_bps
    train_end_dt = pd.Timestamp("2009-12-31", tz="UTC")
    val_end_dt = pd.Timestamp("2017-12-31", tz="UTC")
    direct = _evaluate_config(
        close, BASELINE[0], BASELINE[1], BASELINE[2], cost, train_end_dt, val_end_dt
    )

    assert abs(direct["train_sharpe"] - baseline_row["train_sharpe"]) < 1e-9
    assert abs(direct["val_sharpe"] - baseline_row["val_sharpe"]) < 1e-9
    assert abs(direct["test_sharpe"] - baseline_row["test_sharpe"]) < 1e-9


# --- Synthetic unit tests (no real price fetch; original 4 tests above retained) ---


def _plateau_df(rows: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    return df.set_index(["lookback", "skip", "top_fraction"])


def _row(lb, sk, tf, label, tr=0.0, va=0.0, te=0.0):
    return {
        "lookback": lb,
        "skip": sk,
        "top_fraction": tf,
        "label": label,
        "train_sharpe": tr,
        "val_sharpe": va,
        "test_sharpe": te,
        "test_ann_return": 0.0,
        "test_max_dd": 0.0,
    }


def test_format_plateau_markdown_renders_rows_and_baseline_summary() -> None:
    df = _plateau_df(
        [
            _row(252, 21, 0.5, "baseline", tr=1.23456, va=-0.5, te=2.0),
            _row(226, 21, 0.5, "lookback_low", tr=1.0, va=0.25, te=2.05),
        ]
    )
    out = format_plateau_markdown(df, baseline=BASELINE)
    assert out.startswith("## Parameter Plateau Analysis\n")
    assert "Baseline: lookback=252, skip=21, top_fraction=0.5\n" in out
    # Row formatting: top_fraction 2dp, Sharpes 4dp.
    assert "| baseline | 252 | 21 | 0.50 | 1.2346 | -0.5000 | 2.0000 |" in out
    assert "| lookback_low | 226 | 21 | 0.50 | 1.0000 | 0.2500 | 2.0500 |" in out
    assert "**Baseline (train, val, test Sharpe):** 1.235, -0.500, 2.000\n" in out
    # threshold = max(0.1, 2.0*0.10)=0.2; both test values within 0.2 of 2.0.
    assert "**Stability:** 2 of 2 perturbed configs within ±10% of baseline test Sharpe (2.000).\n" in out


def test_format_plateau_markdown_omits_stability_without_baseline() -> None:
    df = _plateau_df([_row(226, 21, 0.5, "lookback_low", tr=1.0, va=0.0, te=1.0)])
    out = format_plateau_markdown(df, baseline=BASELINE)
    assert "| lookback_low | 226 | 21 | 0.50 |" in out
    assert "**Baseline (train, val, test Sharpe):**" not in out
    assert "**Stability:**" not in out


def test_format_plateau_markdown_stability_threshold_positive_baseline() -> None:
    # baseline_test=1.0 -> threshold max(0.1, 0.1)=0.1; NaN test value dropped.
    df = _plateau_df(
        [
            _row(252, 21, 0.5, "baseline", te=1.0),
            _row(226, 21, 0.5, "low", te=1.05),
            _row(277, 21, 0.5, "high", te=1.2),
            _row(252, 18, 0.5, "skip_low", te=float("nan")),
        ]
    )
    out = format_plateau_markdown(df, baseline=BASELINE)
    assert "**Stability:** 2 of 3 perturbed configs within ±10% of baseline test Sharpe (1.000).\n" in out


def test_format_plateau_markdown_stability_threshold_nonpositive_and_small() -> None:
    # Nonpositive baseline -> threshold is the 0.1 absolute floor.
    df = _plateau_df(
        [
            _row(252, 21, 0.5, "baseline", te=-1.0),
            _row(226, 21, 0.5, "low", te=-1.05),
            _row(277, 21, 0.5, "high", te=-0.5),
        ]
    )
    out = format_plateau_markdown(df, baseline=BASELINE)
    assert "**Stability:** 2 of 3 perturbed configs within ±10% of baseline test Sharpe (-1.000).\n" in out
    # Tiny positive baseline (<1.0) -> 10% of baseline is below the 0.1 floor.
    df2 = _plateau_df(
        [
            _row(252, 21, 0.5, "baseline", te=0.01),
            _row(226, 21, 0.5, "low", te=0.05),
            _row(277, 21, 0.5, "high", te=0.2),
        ]
    )
    out2 = format_plateau_markdown(df2, baseline=BASELINE)
    assert "**Stability:** 2 of 3 perturbed configs within ±10% of baseline test Sharpe (0.010).\n" in out2


def test_format_plateau_markdown_baseline_top_fraction_tolerance() -> None:
    # Detection requires |top_fraction - baseline| < 1e-6 (lookback/skip exact).
    within = _plateau_df([_row(252, 21, 0.5 + 5e-7, "baseline", te=1.0)])
    assert "**Baseline (train, val, test Sharpe):**" in format_plateau_markdown(within, baseline=BASELINE)
    outside = _plateau_df([_row(252, 21, 0.5 + 2e-6, "baseline", te=1.0)])
    assert "**Baseline (train, val, test Sharpe):**" not in format_plateau_markdown(outside, baseline=BASELINE)


def test_format_plateau_markdown_empty_frame_has_header_only() -> None:
    cols = [
        "lookback", "skip", "top_fraction", "label",
        "train_sharpe", "val_sharpe", "test_sharpe",
        "test_ann_return", "test_max_dd",
    ]
    empty = pd.DataFrame(columns=cols).set_index(["lookback", "skip", "top_fraction"])
    out = format_plateau_markdown(empty, baseline=BASELINE)
    assert out.startswith("## Parameter Plateau Analysis\n")
    assert "Baseline: lookback=252, skip=21, top_fraction=0.5\n" in out
    assert "**Baseline (train, val, test Sharpe):**" not in out
    assert "**Stability:**" not in out


def test_format_plateau_markdown_baseline_nan_test_reports_nan_and_zero_matches() -> None:
    df = _plateau_df(
        [
            _row(252, 21, 0.5, "baseline", tr=1.0, va=0.5, te=float("nan")),
            _row(226, 21, 0.5, "low", tr=0.9, va=0.4, te=1.05),
        ]
    )
    out = format_plateau_markdown(df, baseline=BASELINE)
    assert "**Baseline (train, val, test Sharpe):** 1.000, 0.500, nan\n" in out
    # The NaN baseline test Sharpe makes the ±10% match degenerate: zero of one.
    assert "**Stability:** 0 of 1 perturbed configs within ±10% of baseline test Sharpe (nan).\n" in out


def test_format_plateau_markdown_baseline_nan_train_val_but_finite_test() -> None:
    df = _plateau_df(
        [
            _row(252, 21, 0.5, "baseline", tr=float("nan"), va=float("nan"), te=1.0),
            _row(226, 21, 0.5, "low", tr=0.9, va=0.4, te=1.05),
        ]
    )
    out = format_plateau_markdown(df, baseline=BASELINE)
    assert "**Baseline (train, val, test Sharpe):** nan, nan, 1.000\n" in out
    assert "**Stability:** 2 of 2 perturbed configs within ±10% of baseline test Sharpe (1.000).\n" in out


def test_format_plateau_markdown_perturbed_nan_train_val_finite_test() -> None:
    df = _plateau_df(
        [
            _row(252, 21, 0.5, "baseline", tr=1.0, va=0.5, te=1.0),
            _row(226, 21, 0.5, "low", tr=float("nan"), va=float("nan"), te=1.02),
        ]
    )
    out = format_plateau_markdown(df, baseline=BASELINE)
    assert "| low | 226 | 21 | 0.50 | nan | nan | 1.0200 |" in out
    assert "**Stability:** 2 of 2 perturbed configs within ±10% of baseline test Sharpe (1.000).\n" in out


def test_parameter_perturbation_synthetic_structure_truncation_and_cost(monkeypatch) -> None:
    calls: list[tuple] = []

    def fake(close, lb, sk, tf, cost, tr_dt, va_dt):
        calls.append((lb, sk, tf, cost))
        return {
            "lookback": lb, "skip": sk, "top_fraction": tf,
            "train_sharpe": 0.0, "val_sharpe": 0.0, "test_sharpe": 0.0,
            "test_ann_return": 0.0, "test_max_dd": 0.0,
        }

    monkeypatch.setattr(stats_mod, "_evaluate_config", fake)
    df = parameter_perturbation(pd.DataFrame(), baseline=(252, 21, 0.5), pct=0.10)
    assert df.index.names == ["lookback", "skip", "top_fraction"]
    assert list(df.columns) == [
        "label", "train_sharpe", "val_sharpe", "test_sharpe", "test_ann_return", "test_max_dd"
    ]
    # 1 baseline + 6 individual + 8 joint.
    assert len(df) == 15
    assert len(calls) == 15
    # Baseline evaluated first.
    assert calls[0][:3] == (252, 21, 0.5)
    # int() truncation: 252*0.9=226.8->226, 252*1.1=277.2->277, 21*0.9=18.9->18, 21*1.1=23.1->23.
    assert calls[1][:3] == (226, 21, 0.5)
    assert calls[2][:3] == (277, 21, 0.5)
    assert calls[3][:3] == (252, 18, 0.5)
    assert calls[4][:3] == (252, 23, 0.5)
    assert calls[5][:3] == (252, 21, 0.45)
    assert calls[6][:3] == (252, 21, 0.55)
    # Joint block: lb outer, then skip, then top_fraction.
    assert calls[7][:3] == (226, 18, 0.45)
    assert calls[14][:3] == (277, 23, 0.55)
    labels = set(df["label"])
    assert labels == {"baseline", "lookback_low", "lookback_high", "skip_low", "skip_high", "topfrac_low", "topfrac_high", "joint"}
    assert df.loc[(252, 21, 0.5), "label"] == "baseline"
    # Cost passed is commission+slippage (frozen config), identical for every call.
    commission_bps, slippage_bps = stats_mod.get_cost_params()
    assert {c[3] for c in calls} == {commission_bps + slippage_bps}


def test_parameter_perturbation_synthetic_error_row_is_nan_not_raised(monkeypatch, capsys) -> None:
    def fake(close, lb, sk, tf, cost, tr_dt, va_dt):
        if (lb, sk, tf) == (226, 21, 0.5):
            raise ValueError("boom")
        return {
            "lookback": lb, "skip": sk, "top_fraction": tf,
            "train_sharpe": 1.0, "val_sharpe": 1.0, "test_sharpe": 1.0,
            "test_ann_return": 0.0, "test_max_dd": 0.0,
        }

    monkeypatch.setattr(stats_mod, "_evaluate_config", fake)
    df = parameter_perturbation(pd.DataFrame(), baseline=(252, 21, 0.5), pct=0.10)
    assert len(df) == 15
    bad = df.loc[(226, 21, 0.5)]
    # Joint rows do not include (226,21,0.5), so this index is unique.
    assert bad["label"] == "lookback_low"
    assert np.isnan(bad["test_sharpe"])
    assert "Perturbation error (226,21,0.5): boom" in capsys.readouterr().out


@pytest.mark.parametrize("exc", [ValueError, KeyError, RuntimeError])
def test_parameter_perturbation_baseline_failure_propagates(monkeypatch, exc) -> None:
    # The baseline is evaluated outside the per-perturbation try/except: a
    # baseline failure must propagate rather than be silently dropped from the
    # design, because the plateau summary has no anchor without it.
    def fake(*args, **kwargs):
        raise exc("baseline boom")

    monkeypatch.setattr(stats_mod, "_evaluate_config", fake)
    with pytest.raises(exc):
        parameter_perturbation(pd.DataFrame(), baseline=(252, 21, 0.5))


def _synthetic_close_weights():
    idx = pd.bdate_range("2020-01-01", periods=6, tz="UTC")
    close = pd.DataFrame(
        {"AAA": [100.0, 110.0, 121.0, 121.0, 133.1, 133.1], "BBB": [100.0] * 6},
        index=idx,
    )
    weights = pd.DataFrame(
        {
            "AAA": [0.0, 1.0, 0.5, 1.0, 0.0, 0.0],
            "BBB": [0.0, 0.0, 0.5, 0.0, 1.0, 1.0],
        },
        index=idx,
    )
    return idx, close, weights


def test_evaluate_config_synthetic_cost_and_inclusive_splits(monkeypatch) -> None:
    from src.evaluation.sharpe import backtest_sharpe_ratio

    idx, close, weights = _synthetic_close_weights()
    monkeypatch.setattr(stats_mod, "build_weights", lambda c, **kw: weights)
    # Gross port returns: [0, .1, .05, 0, 0, 0]; turnover: [0,1,1,1,2,0].
    # cost=0.01 -> net [0, .09, .04, -.01, -.02, 0].
    # train_end=idx[1], val_end=idx[3] (both inclusive): [0,.09] / [.04,-.01] / [-.02,0].
    out = _evaluate_config(close, 10, 2, 0.5, 0.01, idx[1], idx[3])
    assert out["lookback"] == 10 and out["skip"] == 2 and out["top_fraction"] == 0.5
    assert abs(out["train_sharpe"] - backtest_sharpe_ratio(pd.Series([0.0, 0.09]))) < 1e-6
    assert abs(out["val_sharpe"] - backtest_sharpe_ratio(pd.Series([0.04, -0.01]))) < 1e-6
    assert abs(out["test_sharpe"] - backtest_sharpe_ratio(pd.Series([-0.02, 0.0]))) < 1e-6
    # Zero cost removes the turnover drag exactly.
    free = _evaluate_config(close, 10, 2, 0.5, 0.0, idx[1], idx[3])
    assert abs(free["train_sharpe"] - backtest_sharpe_ratio(pd.Series([0.0, 0.10]))) < 1e-6


def test_evaluate_config_intersects_close_and_weights_indexes(monkeypatch) -> None:
    idx, close, weights = _synthetic_close_weights()
    # Drop the last weights row and add an extra future row: intersection keeps 6-1=5 rows.
    w2 = weights.iloc[:-1].copy()
    extra = weights.iloc[[-1]].copy()
    extra.index = pd.DatetimeIndex([idx[-1] + pd.offsets.BDay(1)])
    w2 = pd.concat([w2, extra])
    monkeypatch.setattr(stats_mod, "build_weights", lambda c, **kw: w2)
    out = _evaluate_config(close, 10, 2, 0.5, 0.0, idx[1], idx[3])
    # Test segment now has only idx[4] (net 0.0) -> len<=1 => sharpe NaN, ann/dd still computed.
    assert np.isnan(out["test_sharpe"])
    assert out["test_ann_return"] == 0.0
    assert out["test_max_dd"] == 0.0


def test_evaluate_config_empty_and_singleton_segments() -> None:
    idx = pd.bdate_range("2020-01-01", periods=30, tz="UTC")
    close = pd.DataFrame(
        {
            "AAA": 100.0 * np.exp(np.linspace(0, 0.3, 30)),
            "BBB": 100.0 * np.exp(np.linspace(0, 0.1, 30)),
        },
        index=idx,
    )
    # Everything in test: train/val empty -> NaN sharpe.
    out = _evaluate_config(
        close, 5, 1, 0.5, 0.0,
        pd.Timestamp("2019-01-01", tz="UTC"), pd.Timestamp("2019-06-01", tz="UTC"),
    )
    assert np.isnan(out["train_sharpe"]) and np.isnan(out["val_sharpe"])
    assert np.isfinite(out["test_sharpe"])
    # Single test row: sharpe NaN (len<=1) but ann-return/max-dd computed (len>0).
    out2 = _evaluate_config(close, 5, 1, 0.5, 0.0, idx[5], idx[-2])
    assert np.isnan(out2["test_sharpe"])
    assert np.isfinite(out2["test_ann_return"]) and np.isfinite(out2["test_max_dd"])
    # Everything in train: val/test empty -> NaN incl. ann-return/max-dd.
    out3 = _evaluate_config(
        close, 5, 1, 0.5, 0.0,
        pd.Timestamp("2020-12-31", tz="UTC"), pd.Timestamp("2021-06-01", tz="UTC"),
    )
    assert np.isnan(out3["val_sharpe"]) and np.isnan(out3["test_sharpe"])
    assert np.isnan(out3["test_ann_return"]) and np.isnan(out3["test_max_dd"])


def test_evaluate_config_flat_prices_zero_returns() -> None:
    idx = pd.bdate_range("2020-01-01", periods=60, tz="UTC")
    close = pd.DataFrame({"AAA": 100.0, "BBB": 100.0}, index=idx)
    out = _evaluate_config(
        close, 10, 2, 0.5, 0.0,
        pd.Timestamp("2020-02-01", tz="UTC"), pd.Timestamp("2020-03-01", tz="UTC"),
    )
    assert out["train_sharpe"] == 0.0
    assert out["val_sharpe"] == 0.0
    assert out["test_sharpe"] == 0.0
    assert out["test_ann_return"] == 0.0
    assert out["test_max_dd"] == 0.0
    # With a nonzero cost the early weight ramp alone creates turnover drag.
    costly = _evaluate_config(
        close, 10, 2, 0.5, 0.01,
        pd.Timestamp("2020-02-01", tz="UTC"), pd.Timestamp("2020-03-01", tz="UTC"),
    )
    assert costly["train_sharpe"] < 0.0