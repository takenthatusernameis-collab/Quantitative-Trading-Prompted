"""Tests for the cryptofunding_001 evaluation (Cycle 944; corrected in Cycle 945)."""
from __future__ import annotations

import sys
from datetime import UTC
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

import research.cryptofunding_001_evaluation as ev
import research.eval_cryptofunding as core
from research.eval_cryptofunding import (
    Book,
    CostModel,
    RuleSpec,
)


@pytest.fixture(scope="module")
def payload():
    return ev.build_payload()


@pytest.fixture(scope="module")
def headline_book():
    paths = {base: core.load_carry_path(base) for base in core.BASE_SYMBOLS}
    rule = next(r for r in core.RULES if r.rule_id == ev.HEADLINE_RULE)
    return core.portfolio_book(paths, rule)


def test_frozen_config_loads():
    config = ev.load_frozen_config()
    assert config["candidate_id"] == "cryptofunding_001"
    assert config["universe"] == ["BTCUSDT", "ETHUSDT"]


def test_evaluation_runs(payload):
    assert payload["data_unchanged"] is True
    assert payload["config_unchanged"] is True
    assert payload["artifacts_unchanged"] is True
    assert payload["overall"] == "PASS"


def test_frozen_cost_model_is_the_configured_one(payload):
    config = payload["config"]
    cost_model = payload["cost_model"]
    assert cost_model["kind"] == "flat"
    assert cost_model["flat_bps_per_unit"] == config["total_round_trip_bps"] == 5.0
    assert cost_model["capital_charge_annual"] == config["capital_charge_annual"] == 0.02


def test_headline_is_net_of_the_frozen_cost_model(payload, headline_book):
    """The published headline must be the frozen configuration's net return.

    The net series is rebuilt here from the book's primitives (gross return,
    turnover and the spot leg's notional), independently of the evaluator's
    own cost-model helper, and the annualized result must match the published
    headline. This is the regression guard for the Cycle 944 defect, in which
    the headline was computed with 0.02 bp/unit and no capital charge.
    """
    net = (
        headline_book.gross
        - headline_book.turnover * (5.0 / 10000.0)
        - headline_book.spot_notional * (0.02 / 365.0)
    )
    expected = core.annualized_return(net, 365)
    assert payload["portfolio_net_ann"] == pytest.approx(expected, abs=1e-12)
    assert payload["portfolio_net_ann"] < payload["portfolio_gross_ann"] - 0.01


def test_cycle944_published_numbers_are_reproduced(payload):
    """The superseded Cycle 944 figures stay verifiable from the same run."""
    published = payload["published_cycle944"]
    assert published["applied_cost_bps_per_unit"] == 0.02
    assert published["headline_net_ann"] == pytest.approx(0.137746, abs=5e-6)
    assert published["per_symbol_mean_oos_sharpe"]["always_on"] == pytest.approx(
        9.209, abs=5e-3
    )
    assert published["per_symbol_mean_oos_sharpe"]["funding_positive_sameday"] == pytest.approx(
        1.762, abs=5e-3
    )
    assert published["per_symbol_mean_oos_sharpe"]["funding_positive_lagged"] == pytest.approx(
        0.977, abs=5e-3
    )


def test_reconciliation_reproduces_the_prior_cycle_record(payload):
    """The prior cycles' published figures are reproduced under their own models."""
    always_on = payload["reconciliation"]["always_on"]
    assert always_on["cycle891_flat_3bp"]["full_ann"] == pytest.approx(0.127694, abs=5e-6)
    assert always_on["cycle891_flat_3bp"]["oos_sharpe"] == pytest.approx(11.144, abs=5e-3)
    assert always_on["cycle892_venue_taker_rf"]["full_ann"] == pytest.approx(0.092190, abs=5e-6)
    assert always_on["cycle892_venue_taker_rf"]["oos_sharpe"] == pytest.approx(1.516, abs=5e-3)
    lagged = payload["reconciliation"]["funding_positive_lagged"]
    assert lagged["cycle891_flat_3bp"]["full_ann"] == pytest.approx(0.105340, abs=5e-6)
    assert lagged["cycle891_flat_3bp"]["oos_sharpe"] == pytest.approx(1.128, abs=5e-3)
    assert lagged["cycle892_venue_taker_rf"]["full_ann"] == pytest.approx(0.019706, abs=5e-6)


def test_promotion_gate_fails_for_every_rule(payload):
    for rule_id, gate in payload["per_symbol_gate_results"].items():
        assert gate["promotion_gate_pass"] is False, rule_id
        assert gate["trade_count_criterion_pass"] is False, rule_id
    assert payload["per_symbol_gate_results"]["always_on"][
        "pooled_oos_position_round_trips"
    ] == 0
    for rule_id in ("funding_positive_sameday", "funding_positive_lagged"):
        assert payload["per_symbol_gate_results"][rule_id][
            "pooled_oos_position_round_trips"
        ] == 95


def test_committed_report_matches_the_generator(payload):
    assert ev.OUT_REPORT.read_text() == ev.render_report(payload)
    assert ev.OUT_EXP.read_text() == ev.render_experiment(payload)


def _synthetic_book(dates=None, gross_daily=0.001, turnover_daily=0.0001):
    """Build a synthetic Book with constant returns and turnover for unit tests."""
    if dates is None:
        dates = pd.date_range("2024-01-01", periods=10, freq="D", tz=UTC)
    gross = pd.Series(gross_daily, index=dates)
    turnover = pd.Series(turnover_daily, index=dates)
    turnover_spot = pd.Series(turnover_daily / 2.0, index=dates)
    turnover_perp = pd.Series(turnover_daily / 2.0, index=dates)
    positions = pd.DataFrame(
        {"BTCUSDT_position": pd.Series(1.0, index=dates)}, index=dates
    )
    weights = pd.DataFrame(
        {
            "BTCUSDT_spot": pd.Series(0.5, index=dates),
            "BTCUSDT_perp": pd.Series(-0.5, index=dates),
        },
        index=dates,
    )
    rule = RuleSpec(
        rule_id="test", label="test", kind="always", look_ahead=False, note="synthetic"
    )
    return Book(
        name="test",
        symbol="BTCUSDT",
        rule=rule,
        weight=0.5,
        turnover_convention="drift",
        gross=gross,
        turnover=turnover,
        turnover_spot=turnover_spot,
        turnover_perp=turnover_perp,
        positions=positions,
        weights=weights,
        entries=1,
        exits=0,
        spot_notional_series=pd.Series(0.5, index=dates),
    )


def test_annualized_return_synthetic():
    r = pd.Series([0.001] * 10)
    expected = (1.001 ** 365) - 1.0
    assert core.annualized_return(r, 365) == pytest.approx(expected, abs=1e-12)


def test_annualized_return_empty_returns_nan():
    r = pd.Series([], dtype=float)
    assert np.isnan(core.annualized_return(r, 365))


def test_annualized_return_constant_zero():
    r = pd.Series([0.0] * 10)
    assert core.annualized_return(r, 365) == 0.0


def test_max_drawdown_synthetic():
    r = pd.Series([0.05, -0.10, 0.02, -0.05, 0.03])
    cum = (1.0 + r).cumprod()
    running_max = cum.expanding().max()
    dd = cum / running_max - 1.0
    expected = float(dd.min())
    assert core.max_drawdown(r) == pytest.approx(expected, abs=1e-12)


def test_max_drawdown_monotonic_increasing():
    r = pd.Series([0.01, 0.01, 0.01, 0.01, 0.01])
    assert core.max_drawdown(r) == 0.0


def test_sortino_canonical_synthetic():
    r = pd.Series([0.01, -0.005, 0.02, -0.01, 0.015, -0.008])
    downside = r[r < 0]
    downside_vol = float(downside.std(ddof=1) * np.sqrt(365))
    ann_excess = float(r.mean() * 365) - 0.0
    expected = float(ann_excess / downside_vol)
    assert core.sortino_canonical(r, 365, 0.0) == pytest.approx(expected, abs=1e-12)


def test_sortino_canonical_no_downside_returns_zero():
    r = pd.Series([0.01, 0.02, 0.015, 0.03])
    assert core.sortino_canonical(r, 365, 0.0) == 0.0


def test_sortino_canonical_insufficient_data_returns_zero():
    r = pd.Series([0.01])
    assert core.sortino_canonical(r, 365, 0.0) == 0.0


def test_capital_charge_series_zero_rate():
    book = _synthetic_book()
    result = core.capital_charge_series(book, 0.0)
    assert (result == 0.0).all()


def test_capital_charge_series_positive_rate():
    book = _synthetic_book()
    rate = 0.02
    expected = book.spot_notional * (rate / 365.0)
    result = core.capital_charge_series(book, rate)
    pd.testing.assert_series_equal(result, expected)


def test_fee_series_flat_model():
    book = _synthetic_book()
    model = CostModel(key="flat", label="flat", kind="flat", flat_bps=3.0)
    expected = book.turnover * (3.0 / 10000.0)
    result = core.fee_series(book, model)
    pd.testing.assert_series_equal(result, expected)


def test_fee_series_venue_model():
    book = _synthetic_book()
    model = CostModel(
        key="venue", label="venue", kind="venue", spot_bps=10.0, perp_bps=5.0
    )
    expected = (
        book.turnover_spot * (10.0 / 10000.0)
        + book.turnover_perp * (5.0 / 10000.0)
    )
    result = core.fee_series(book, model)
    pd.testing.assert_series_equal(result, expected)


def test_net_series_flat_cost():
    book = _synthetic_book()
    expected = book.gross - book.turnover * (3.0 / 10000.0)
    result = core.net_series(book, 3.0)
    pd.testing.assert_series_equal(result, expected)


def test_net_series_model_venue():
    book = _synthetic_book()
    model = CostModel(
        key="venue",
        label="venue",
        kind="venue",
        spot_bps=10.0,
        perp_bps=5.0,
        capital_rate_annual=0.02,
    )
    expected = (
        book.gross
        - core.fee_series(book, model)
        - core.capital_charge_series(book, 0.02)
    )
    result = core.net_series_model(book, model)
    pd.testing.assert_series_equal(result, expected)


def test_sample_index_synthetic():
    idx = pd.date_range("2019-01-01", periods=2000, freq="D", tz=UTC)
    result = core.sample_index(idx, "train")
    assert result[0] == pd.Timestamp("2020-01-02", tz=UTC)
    assert result[-1] == pd.Timestamp("2022-12-31", tz=UTC)
    assert len(result) > 0
