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
