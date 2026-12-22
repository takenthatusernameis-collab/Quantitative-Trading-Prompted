"""Regression guard for src/evaluation/statistics.py.

That module implements the multiple-testing-aware statistics used by the
promotion gates and PSR quantities: block bootstrap Sharpe distributions,
Probabilistic Sharpe Ratio, Deflated Sharpe Ratio, PBO/CSCV, FDR control,
parameter-plateau perturbations and their markdown formatter. It had no
dedicated test file -- only indirect coverage via imports elsewhere.

These synthetic tests pin the closed forms (DSR e_max, BH thresholds,
bootstrap length/determinism), degenerate-input behaviour (total functions
that never raise), and output shapes/ranges. They never read the canonical
state, never write anything, and never touch data/raw or the network.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy import stats

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.evaluation import statistics as st

# --- helpers ---

def _make_returns(n: int = 1000, mean: float = 0.001, std: float = 0.01, seed: int = 0) -> pd.Series:
    rng = np.random.default_rng(seed)
    return pd.Series(rng.normal(mean, std, size=n), index=pd.bdate_range("2015-01-01", periods=n))


def _make_close(n_assets: int = 4, days: int = 4500, seed: int = 1) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    index = pd.bdate_range("2004-01-01", periods=days).tz_localize("UTC")
    rets = rng.normal(0.0005, 0.015, size=(days, n_assets))
    prices = np.exp(np.cumsum(rets, axis=0)) * 100.0
    return pd.DataFrame(prices, index=index, columns=[f"ASSET{i}" for i in range(n_assets)])


# --- block_bootstrap_sharpe ---

def test_block_bootstrap_sharpe_constant_series() -> None:
    out = st.block_bootstrap_sharpe(pd.Series(np.ones(500)), seed=3, n_samples=100)
    assert out.shape == (100,)
    assert np.all(out == 0.0)


def test_block_bootstrap_sharpe_length_and_finiteness() -> None:
    rets = _make_returns()
    out = st.block_bootstrap_sharpe(rets, n_samples=200, block_size=22, seed=7)
    assert out.shape == (200,)
    assert np.all(np.isfinite(out))


def test_block_bootstrap_sharpe_seed_determinism() -> None:
    rets = _make_returns()
    a = st.block_bootstrap_sharpe(rets, n_samples=150, seed=11)
    b = st.block_bootstrap_sharpe(rets, n_samples=150, seed=11)
    np.testing.assert_array_equal(a, b)


def test_block_bootstrap_sharpe_periods_per_year_passthrough() -> None:
    rets = _make_returns()
    out = st.block_bootstrap_sharpe(rets, n_samples=60, seed=5, periods_per_year=365)
    assert out.shape == (60,)


# --- compute_psr ---

def test_compute_psr_keys_and_ranges() -> None:
    rets = _make_returns(mean=0.001)
    res = st.compute_psr(rets, n_bootstrap=200, seed=1)
    expected_keys = {
        "psr_normal", "psr_empirical", "sharpe_observed", "sharpe_se", "sr_target",
        "bootstrap_mean", "bootstrap_std", "ci_lower", "ci_upper", "n_bootstrap",
        "bootstrap_sharpes",
    }
    assert set(res) == expected_keys
    assert 0.0 <= res["psr_normal"] <= 1.0
    assert 0.0 <= res["psr_empirical"] <= 1.0
    assert res["n_bootstrap"] == 200
    assert res["bootstrap_sharpes"].shape == (200,)
    assert np.all(np.isfinite(res["bootstrap_sharpes"]))
    assert res["ci_lower"] <= res["sharpe_observed"] <= res["ci_upper"]


def test_compute_psr_seed_determinism() -> None:
    rets = _make_returns()
    a = st.compute_psr(rets, n_bootstrap=120, seed=2)
    b = st.compute_psr(rets, n_bootstrap=120, seed=2)
    np.testing.assert_array_equal(a["bootstrap_sharpes"], b["bootstrap_sharpes"])
    assert a["psr_normal"] == b["psr_normal"]


def test_compute_psr_positive_drift_gives_high_psr() -> None:
    rets = pd.Series(0.001 + np.random.default_rng(9).normal(0, 0.0002, 1000))
    res = st.compute_psr(rets, sr_target=0.0, n_bootstrap=200, seed=4)
    assert res["psr_normal"] > 0.9
    assert res["psr_empirical"] > 0.9


def test_compute_psr_constant_series_degenerate() -> None:
    res = st.compute_psr(pd.Series(np.ones(300)), sr_target=0.0, n_bootstrap=80, seed=6)
    assert res["sharpe_se"] == 0.0
    assert res["psr_normal"] == 0.0
    assert res["psr_empirical"] == 0.0


# --- compute_dsr ---

def test_compute_dsr_keys_and_bounds() -> None:
    rets = _make_returns()
    res = st.compute_dsr(rets, n_configs=50, seed=8)
    expected_keys = {
        "dsr", "dsr_probability", "n_configs", "sr_observed", "sharpe_se",
        "sr_threshold", "e_max", "sr_target", "n_bootstrap", "bootstrap_mean",
        "bootstrap_std", "ci_lower", "ci_upper", "bootstrap_sharpes",
    }
    assert set(res) == expected_keys
    assert res["n_configs"] == 50
    assert 0.0 <= res["dsr_probability"] <= 1.0
    assert np.all(np.isfinite(res["bootstrap_sharpes"]))


def test_compute_dsr_closed_form_e_max() -> None:
    for n in (2, 10, 100):
        ln_n = math.log(n)
        expected = math.sqrt(2 * ln_n) - (math.log(ln_n) + math.log(4 * math.pi)) / (
            2 * math.sqrt(2 * ln_n)
        )
        actual = st.compute_dsr(_make_returns(seed=n), n_configs=n, seed=8)["e_max"]
        assert actual == pytest.approx(expected, rel=1e-12)


def test_compute_dsr_formula() -> None:
    rets = _make_returns(seed=3)
    res = st.compute_dsr(rets, n_configs=25, seed=8)
    se = res["sharpe_se"]
    if se > 0:
        assert res["sr_threshold"] == pytest.approx(0.0 + se * res["e_max"], rel=1e-12)
        assert res["dsr"] == pytest.approx(
            (res["sr_observed"] - res["sr_threshold"]) / se, rel=1e-12
        )
    assert res["dsr_probability"] == pytest.approx(float(stats.norm.cdf(res["dsr"])), rel=1e-12)


def test_compute_dsr_deterministic() -> None:
    rets = _make_returns()
    a = st.compute_dsr(rets, n_configs=30, seed=13)
    b = st.compute_dsr(rets, n_configs=30, seed=13)
    assert a["dsr"] == b["dsr"]


# --- compute_pbo ---

def test_compute_pbo_insufficient_configs() -> None:
    df = pd.DataFrame({"train_sharpe": [1.0] * 5, "test_sharpe": [1.0] * 5})
    res = st.compute_pbo(df)
    assert res == {"pbo": np.nan, "error": "insufficient configurations", "n_configs": 5}


def test_compute_pbo_keys_and_range() -> None:
    n = 24
    rng = np.random.default_rng(0)
    df = pd.DataFrame({
        "train_sharpe": rng.normal(1.0, 0.5, n),
        "test_sharpe": rng.normal(0.5, 0.5, n),
    })
    res = st.compute_pbo(df, threshold=0.0, alpha=0.05)
    expected_keys = {
        "pbo", "n_configs", "n_configs_oos_positive", "n_configs_best_is_oos_positive",
        "best_is_config", "rank_correlation_is_oos", "mean_is_sharpe", "mean_oos_sharpe",
        "std_is_sharpe", "std_oos_sharpe", "overfit_ratio", "fdr_alpha",
        "n_significant_after_fdr", "n_rejected_fdr", "p_values", "fdr_rejected",
        "alpha_fit", "beta_fit",
    }
    assert set(res) == expected_keys
    assert res["n_configs"] == n
    assert res["fdr_alpha"] == 0.05
    assert len(res["p_values"]) == n
    assert len(res["fdr_rejected"]) == n
    bic = res["best_is_config"]
    assert set(bic) == {"train_sharpe", "test_sharpe", "is_below_threshold"}
    assert isinstance(bic["is_below_threshold"], bool)
    if not np.isnan(res["pbo"]):
        assert 0.0 <= res["pbo"] <= 1.0


# --- compute_fdr ---

def test_compute_fdr_empty() -> None:
    res = st.compute_fdr(pd.DataFrame({"test_sharpe": pd.Series(dtype=float)}))
    assert res == {"n_tested": 0, "n_significant": 0}


def test_compute_fdr_basic() -> None:
    df = pd.DataFrame(
        {"test_sharpe": np.array([3.0, -3.0, 0.1, 0.2, -0.1, 2.5, -2.5, 0.05])}
    )
    res = st.compute_fdr(df, alpha=0.05)
    expected_keys = {
        "n_tested", "n_significant", "alpha", "mean_p_value", "min_p_value",
        "p_values", "rejected", "sharpe_se",
    }
    assert set(res) == expected_keys
    assert res["n_tested"] == 8
    assert res["alpha"] == 0.05
    assert 0 <= res["n_significant"] <= 8
    assert 0.0 <= res["mean_p_value"] <= 1.0
    assert 0.0 <= res["min_p_value"] <= 1.0
    assert res["p_values"].shape == (8,)
    assert res["rejected"].shape == (8,)
    assert np.all(np.isfinite(res["sharpe_se"]))


# --- _benjamini_hochberg ---

def test_benjamini_hochberg_all_zero_rejects_all() -> None:
    p = pd.Series([0.0, 0.0, 0.0])
    assert st._benjamini_hochberg(p, alpha=0.05).tolist() == [True, True, True]


def test_benjamini_hochberg_all_one_rejects_none() -> None:
    p = pd.Series([1.0, 1.0, 1.0, 1.0])
    assert st._benjamini_hochberg(p, alpha=0.05).tolist() == [False, False, False, False]


def test_benjamini_hochberg_index_preserved() -> None:
    # Step-up direction: rank 2 (p=0.002 <= 0.025) passes but rank 1
    # (p=0.001 <= 0.0167) passes too while rank 3 (0.5) fails; correct
    # step-up rejects ranks up to the largest passing rank only via the
    # prefix rule -- here ranks 1 and 2 pass, rank 3 fails, so index "a"
    # (p=0.5) is not rejected despite a smaller p-value at "c" being so.
    p = pd.Series([0.001, 0.5, 0.002], index=["b", "a", "c"])
    out = st._benjamini_hochberg(p, alpha=0.05)
    assert out.index.tolist() == ["b", "a", "c"]
    assert out.tolist() == [True, False, True]


def test_benjamini_hochberg_known_thresholds() -> None:
    p = pd.Series([0.01, 0.02, 0.03, 0.04, 0.05])
    assert st._benjamini_hochberg(p, alpha=0.05).tolist() == [
        True, True, True, True, True
    ]


# --- format_plateau_markdown ---

def _pert_df() -> pd.DataFrame:
    rows = [
        (252, 21, 0.5, "baseline", 1.0, 0.9, 0.8, 0.1, -0.05),
        (227, 21, 0.5, "lookback_low", np.nan, np.nan, np.nan, np.nan, np.nan),
        (277, 21, 0.5, "lookback_high", 0.9, 0.85, 0.75, 0.09, -0.04),
    ]
    df = pd.DataFrame(
        rows,
        columns=[
            "lookback", "skip", "top_fraction", "label", "train_sharpe",
            "val_sharpe", "test_sharpe", "test_ann_return", "test_max_dd",
        ],
    )
    return df.set_index(["lookback", "skip", "top_fraction"])


def test_format_plateau_markdown_structure() -> None:
    md = st.format_plateau_markdown(_pert_df())
    assert md.startswith("## Parameter Plateau Analysis\n")
    assert "Baseline: lookback=252, skip=21, top_fraction=0.5" in md
    assert (
        "| Perturbation | Lookback | Skip | Top Fraction | Train Sharpe | Val Sharpe | Test Sharpe |"
        in md
    )
    assert "**Baseline (train, val, test Sharpe):** 1.000, 0.900, 0.800" in md
    assert "**Stability:**" in md


def test_format_plateau_markdown_no_baseline() -> None:
    df = _pert_df().drop(index=(252, 21, 0.5))
    md = st.format_plateau_markdown(df)
    assert "**Stability:**" not in md
    assert "| lookback_low |" in md


# --- parameter_perturbation ---

def test_parameter_perturbation_shape_and_baseline() -> None:
    close = _make_close()
    df = st.parameter_perturbation(
        close, baseline=(252, 21, 0.5), pct=0.10,
        train_end="2009-12-31", val_end="2017-12-31",
    )
    assert df.index.names == ["lookback", "skip", "top_fraction"]
    # set_index moves the perturbation keys into the index
    assert list(df.columns) == [
        "label", "train_sharpe", "val_sharpe", "test_sharpe",
        "test_ann_return", "test_max_dd",
    ]
    # 1 baseline + 6 individual + 2^3 joint perturbations
    assert len(df) == 15
    bl = df.loc[(252, 21, 0.5)]
    assert bl["label"] == "baseline"
    lb, sk, tf = bl.name
    assert lb == 252
    assert sk == 21
    assert abs(tf - 0.5) < 1e-12
    labels = set(df["label"])
    assert labels == {
        "baseline", "lookback_low", "lookback_high", "skip_low", "skip_high",
        "topfrac_low", "topfrac_high", "joint",
    }


# --- degenerate / zero-standard-error branches ---


def test_compute_psr_zero_se_branch() -> None:
    # Degenerate (constant) series -> sharpe_se == 0 -> psr_normal falls back
    # to 1.0 if observed > target else 0.0.
    const = pd.Series(np.ones(300))
    res_high = st.compute_psr(const, sr_target=-1.0, n_bootstrap=40, seed=1)
    assert res_high["sharpe_se"] == 0.0
    assert res_high["psr_normal"] == 1.0
    res_low = st.compute_psr(const, sr_target=1.0, n_bootstrap=40, seed=1)
    assert res_low["sharpe_se"] == 0.0
    assert res_low["psr_normal"] == 0.0


def test_compute_dsr_zero_se_branch() -> None:
    const = pd.Series(np.ones(300))
    res = st.compute_dsr(const, n_configs=10, seed=1)
    assert res["sharpe_se"] == 0.0
    assert res["dsr"] == 0.0
    assert res["dsr_probability"] == pytest.approx(0.5)


def test_block_bootstrap_sharpe_small_n_pads_to_n_samples() -> None:
    # n < block_size -> effective_block = max(1, n // 10) >= 1; output still
    # has exactly n_samples finite entries (padded with the full-sample sharpe
    # when too few resamples are estimable).
    rets = pd.Series(np.random.default_rng(0).normal(0.0, 0.01, 5))
    out = st.block_bootstrap_sharpe(rets, n_samples=50, block_size=22, seed=2)
    assert out.shape == (50,)
    assert np.all(np.isfinite(out))
