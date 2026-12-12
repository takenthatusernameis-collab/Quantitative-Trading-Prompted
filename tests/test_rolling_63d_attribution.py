"""Regression guard for research/rolling_63d_attribution.py.

That script is the Cycle-899 refined cohort attribution of the trailing
63 sessions, cited by ``research/reports/rolling_63d_attribution_001.md``
as isolating the cohort carrying the window return (``high_vol_late``,
share_return 2.491, Sharpe -3.772 vs +4.435 for the low-volatility cohort)
and falsifying the "broad, unattributable decline" hypothesis. It had no
test coverage at all (no reference in ``tests/ src/ scripts/``), so a
regression in its degenerate-input handling or its cohort/main contract
could silently rewrite the published attribution. These tests pin, on
synthetic series only:

- the pinned window constant (``WINDOW=63``) and the canonical state path;
- the ``_sharpe`` closed form (canonical annualised Sharpe, rf=0) and its
  fail-closed ``nan`` on empty / single-observation / zero-dispersion input
  (``src.evaluation.sharpe.sharpe_ratio`` itself returns 0.0 there, so the
  ``nan`` guard lives in this script and must not be lost);
- ``main`` end to end on a synthetic 63-session run history injected via a
  monkeypatched ``PaperTradingState.from_yaml`` (never the canonical
  state): exit 0, cohort table printed, dominant-cohort and
  falsification lines printed.

``main`` is invoked only with the fake state class above; it prints to
stdout and writes nothing. The tests never read the canonical state,
never touch ``data/raw`` or the network.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research import rolling_63d_attribution as attribution


def _series(n: int = 63, seed: int = 7) -> pd.Series:
    rng = np.random.default_rng(seed)
    return pd.Series(rng.normal(0.001, 0.01, n))


def test_pinned_constants() -> None:
    assert attribution.WINDOW == 63
    assert attribution.STATE_PATH == (
        REPO_ROOT / "data" / "processed" / "paper_trading_state.yaml"
    )
    assert attribution.STATE_PATH.name == "paper_trading_state.yaml"


def test_sharpe_closed_form() -> None:
    # Canonical convention (rf=0): mean * sqrt(252) / std(ddof=1).
    s = _series()
    expected = float(s.mean() * math.sqrt(252) / s.std(ddof=1))
    assert attribution._sharpe(s) == pytest.approx(expected, rel=1e-12)


def test_sharpe_sign_and_scale() -> None:
    up = pd.Series([0.01, 0.02, 0.015, 0.005] * 4)
    down = -up
    assert attribution._sharpe(up) > 0
    assert attribution._sharpe(down) == pytest.approx(-attribution._sharpe(up))


@pytest.mark.parametrize(
    "returns",
    [
        pd.Series(dtype=float),
        pd.Series([0.01]),
        pd.Series([0.01, 0.01, 0.01]),
        pd.Series([0.0, 0.0]),
    ],
)
def test_sharpe_fail_closed_nan_on_degenerate(returns: pd.Series) -> None:
    assert math.isnan(attribution._sharpe(returns))


def _synthetic_run_history(n: int = 63) -> list[dict]:
    dates = pd.bdate_range("2026-01-05", periods=n)
    # Distinct vol_scale values so qcut quartiles are well defined; the
    # late/high-vol quadrant carries large losses by construction.
    vol = np.linspace(0.4, 1.2, n)
    rets = np.where(np.arange(n) >= n // 2, -0.004, 0.002).astype(float)
    return [
        {
            "date": str(d.date()),
            "daily_return": float(r),
            "vol_scale": float(v),
            "turnover": float(0.05 + 0.001 * i),
            "regime_exposure": 1.0,
            "n_positions": 4,
        }
        for i, (d, v, r) in enumerate(zip(dates, vol, rets))
    ]


def test_main_on_synthetic_state(capsys, monkeypatch) -> None:
    history = _synthetic_run_history()

    class _FakeState:
        @classmethod
        def from_yaml(cls, _path):
            return SimpleNamespace(run_history=history)

    monkeypatch.setattr(attribution, "PaperTradingState", _FakeState)
    assert attribution.main() == 0

    out = capsys.readouterr().out
    assert "window cumulative return:" in out
    assert "window Sharpe:" in out
    for cohort in (
        "high_vol_late",
        "high_vol_early",
        "low_vol_late",
        "low_vol_early",
        "high_vol_all",
        "low_vol_all",
        "late_all",
        "high_vol_and_turnover_spike",
    ):
        assert cohort in out
    assert "dominant cohort:" in out
    assert "single cohort carries >50% of window return:" in out
    assert "falsification condition (broad, unattributable decline):" in out


def test_sharpe_two_observation_closed_form() -> None:
    s = pd.Series([0.02, 0.0])
    expected = float(s.mean() * math.sqrt(252) / s.std(ddof=1))
    assert attribution._sharpe(s) == pytest.approx(expected, rel=1e-12)


def test_sharpe_delegates_list_to_canonical_sharpe_ratio(monkeypatch) -> None:
    calls = []

    def _fake(returns):
        calls.append(returns)
        return 12.5

    monkeypatch.setattr(attribution, "sharpe_ratio", _fake)
    s = pd.Series([0.01, -0.02, 0.03])
    assert attribution._sharpe(s) == 12.5
    assert calls == [[0.01, -0.02, 0.03]]


def test_sharpe_nan_obs_cleaned_by_delegatee_not_local_guard() -> None:
    # Local guard only rejects len<2 / std==0; NaN std passes through and
    # sharpe_ratio cleans NaNs, so this equals the [0.01, 0.02] Sharpe.
    dirty = pd.Series([0.01, float("nan"), 0.02])
    clean = pd.Series([0.01, 0.02])
    assert attribution._sharpe(dirty) == pytest.approx(attribution._sharpe(clean))
    # All-NaN: std is NaN (!= 0), cleaned size 0 -> delegatee returns 0.0.
    assert attribution._sharpe(pd.Series([float("nan"), float("nan")])) == 0.0


def _run_main(history, monkeypatch):
    seen = {}

    class _FakeState:
        @classmethod
        def from_yaml(cls, path):
            seen["path"] = path
            return SimpleNamespace(run_history=history)

    monkeypatch.setattr(attribution, "PaperTradingState", _FakeState)
    assert attribution.main() == 0
    return seen


def _cohort_counts(out: str) -> dict:
    names = {
        "high_vol_late",
        "high_vol_early",
        "low_vol_late",
        "low_vol_early",
        "high_vol_all",
        "low_vol_all",
        "late_all",
        "high_vol_and_turnover_spike",
    }
    counts = {}
    for line in out.splitlines():
        parts = line.split()
        if parts and parts[0] in names:
            counts[parts[0]] = int(parts[1])
    return counts


def test_main_uses_canonical_state_path_and_prints_context(capsys, monkeypatch) -> None:
    seen = _run_main(_synthetic_run_history(), monkeypatch)
    assert seen["path"] == attribution.STATE_PATH
    out = capsys.readouterr().out
    assert any(
        line.startswith("regime_exposure unique values:") and "1.0" in line
        for line in out.splitlines()
    )
    assert any(
        line.startswith("n_positions unique values:") and "4" in line
        for line in out.splitlines()
    )
    assert "vol_scale quartile boundaries:" in out
    assert "=== Cohort attribution (last 63 sessions," in out


def test_main_cohort_counts_mid_and_monotonic_vol(capsys, monkeypatch) -> None:
    _run_main(_synthetic_run_history(), monkeypatch)
    counts = _cohort_counts(capsys.readouterr().out)
    # 63 rows: mid=31 (early=31, late=32); linspace vol -> q4=last 16 (all
    # late), q1=first 16 (all early); rising turnover -> spike == q4 rows.
    assert counts == {
        "high_vol_late": 16,
        "high_vol_early": 0,
        "low_vol_late": 0,
        "low_vol_early": 16,
        "high_vol_all": 16,
        "low_vol_all": 16,
        "late_all": 32,
        "high_vol_and_turnover_spike": 16,
    }


def test_main_dominant_concentrated_true(capsys, monkeypatch) -> None:
    _run_main(_synthetic_run_history(), monkeypatch)
    out = capsys.readouterr().out
    # early 31*0.002=0.062, late 32*-0.004=-0.128, window=-0.066;
    # late_all share = -0.128/-0.066 = 1.939...
    assert "dominant cohort: late_all -> share of window return 1.939" in out
    assert "single cohort carries >50% of window return: True" in out
    assert "falsification condition (broad, unattributable decline): False" in out


def test_main_tail_window_ignores_pre_window_rows(capsys, monkeypatch) -> None:
    history = _synthetic_run_history(70)
    for row in history[:7]:
        row["daily_return"] = -0.5
    for row in history[7:]:
        row["daily_return"] = 0.001
    _run_main(history, monkeypatch)
    out = capsys.readouterr().out
    assert "window cumulative return: 0.063000" in out  # last 63 * 0.001 only


def test_main_sorts_history_by_date(capsys, monkeypatch) -> None:
    history = _synthetic_run_history()
    _run_main(list(reversed(history)), monkeypatch)
    out = capsys.readouterr().out
    assert "window cumulative return: -0.066000" in out
    assert "dominant cohort: late_all" in out


def test_main_short_history_still_uses_all_rows(capsys, monkeypatch) -> None:
    history = _synthetic_run_history(10)
    _run_main(history, monkeypatch)
    out = capsys.readouterr().out
    expected = sum(r["daily_return"] for r in history)
    assert f"window cumulative return: {expected:.6f}" in out
    # Hardcoded title quirk: still says "last 63 sessions" for a 10-row window.
    assert "last 63 sessions" in out


def test_main_zero_window_return_share_nan_branch(capsys, monkeypatch) -> None:
    history = _synthetic_run_history()
    for row in history:
        row["daily_return"] = 0.0
    history[0]["daily_return"] = 0.25
    history[-1]["daily_return"] = -0.25  # exact binary sum 0.0 (win_ret == 0)
    _run_main(history, monkeypatch)
    out = capsys.readouterr().out
    assert "window cumulative return: 0.000000" in out
    assert "dominant cohort: high_vol_late -> share of window return nan" in out
    assert "single cohort carries >50% of window return: False" in out
    assert "falsification condition (broad, unattributable decline): True" in out


def test_main_turnover_spike_empty_when_q4_turnover_low(capsys, monkeypatch) -> None:
    history = _synthetic_run_history()
    for i, row in enumerate(history):
        row["turnover"] = float(0.05 + 0.001 * (len(history) - i))
    _run_main(history, monkeypatch)
    counts = _cohort_counts(capsys.readouterr().out)
    assert counts["high_vol_late"] == 16
    assert counts["high_vol_and_turnover_spike"] == 0


def test_main_identical_vol_scale_fails_closed(monkeypatch) -> None:
    history = _synthetic_run_history()
    for row in history:
        row["vol_scale"] = 1.0

    class _FakeState:
        @classmethod
        def from_yaml(cls, _path):
            return SimpleNamespace(run_history=history)

    monkeypatch.setattr(attribution, "PaperTradingState", _FakeState)
    with pytest.raises(ValueError, match="Bin labels"):
        attribution.main()


def test_main_missing_vol_scale_fails_closed(monkeypatch) -> None:
    history = _synthetic_run_history()
    for row in history:
        row.pop("vol_scale")

    class _FakeState:
        @classmethod
        def from_yaml(cls, _path):
            return SimpleNamespace(run_history=history)

    monkeypatch.setattr(attribution, "PaperTradingState", _FakeState)
    with pytest.raises(KeyError):
        attribution.main()
