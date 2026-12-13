"""Regression guard for research/rolling_63d_attribution_coarse.py.

Read-only coarse bucket attribution of the trailing 63 sessions; previously
had no test coverage. Tests pin constants and pure helpers on synthetic
series only; no state read, no writes, no data/raw, no network.
"""

from __future__ import annotations

import math
import sys
import warnings
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import research.rolling_63d_attribution_coarse as mod


def test_constants():
    assert mod.WINDOW == 63
    assert mod.STATE_PATH.name == "paper_trading_state.yaml"


def test_sharpe_fail_closed():
    assert math.isnan(mod._sharpe(pd.Series([])))
    assert math.isnan(mod._sharpe(pd.Series([1.0])))
    assert math.isnan(mod._sharpe(pd.Series([1.0, 1.0, 1.0])))


def test_sharpe_closed_form():
    s = pd.Series([0.1, -0.05, 0.02, 0.03])
    out = mod._sharpe(s)
    assert np.isfinite(out)


def test_bucket_report_basic():
    wr = pd.Series([0.1, 0.2, -0.05, 0.0], index=range(4))
    mask = pd.Series([True, False, True, False], index=range(4))
    r = mod._bucket_report("b", mask, wr)
    assert r["bucket"] == "b"
    assert r["sessions"] == 2
    assert r["share_sessions"] == round(0.5, 4)
    assert np.isfinite(r["mean_daily_ret"])


def test_bucket_report_zero_total_return():
    wr = pd.Series([0.0, 0.0, 0.0, 0.0], index=range(4))
    mask = pd.Series([True, True, False, False], index=range(4))
    r = mod._bucket_report("b", mask, wr)
    assert r["share_return"] is None  # nan -> None


def test_bucket_report_single_session_sharpe_none():
    wr = pd.Series([0.1, 0.2, 0.3, 0.4], index=range(4))
    mask = pd.Series([True, False, False, False], index=range(4))
    r = mod._bucket_report("b", mask, wr)
    assert r["sharpe"] is None
    assert r["sessions"] == 1


# --- Extensions (session 11): exact closed forms and main() on fake state ---


def _expected_sharpe(values):
    arr = np.asarray(values, dtype=float)
    return float(arr.mean() * 252 / (arr.std(ddof=1) * math.sqrt(252)))


def test_constants_full_paths():
    assert mod.WINDOW == 63
    assert mod.REPO_ROOT == REPO_ROOT
    assert mod.STATE_PATH == REPO_ROOT / "data" / "processed" / "paper_trading_state.yaml"
    assert mod.STATE_PATH.parent.name == "processed"


def test_sharpe_closed_form_exact():
    values = [0.1, -0.05, 0.02, 0.03]
    assert mod._sharpe(pd.Series(values)) == pytest.approx(_expected_sharpe(values), rel=1e-12)
    assert mod._sharpe(pd.Series([0.02, 0.01])) == pytest.approx(
        _expected_sharpe([0.02, 0.01]), rel=1e-12
    )
    negative = mod._sharpe(pd.Series([-0.02, 0.01]))
    assert negative == pytest.approx(_expected_sharpe([-0.02, 0.01]), rel=1e-12)
    assert negative < 0


def test_sharpe_nonfinite_cleaned_by_delegatee():
    # _sharpe's own guard only checks length/std==0; NaN/inf std is not 0,
    # so the call delegates and sharpe_ratio drops non-finite values.
    expected = _expected_sharpe([0.01, 0.02])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        assert mod._sharpe(pd.Series([0.01, float("nan"), 0.02])) == pytest.approx(
            expected, rel=1e-12
        )
        assert mod._sharpe(pd.Series([float("inf"), 0.01, 0.02])) == pytest.approx(
            expected, rel=1e-12
        )


def test_sharpe_guards_do_not_delegate(monkeypatch):
    calls = []

    def fake_sharpe(values):
        calls.append(values)
        return 2.5

    monkeypatch.setattr(mod, "sharpe_ratio", fake_sharpe)
    assert math.isnan(mod._sharpe(pd.Series([])))
    assert math.isnan(mod._sharpe(pd.Series([1.0])))
    assert math.isnan(mod._sharpe(pd.Series([1.0, 1.0, 1.0])))
    assert calls == []
    assert mod._sharpe(pd.Series([0.01, 0.02])) == 2.5
    assert calls == [[0.01, 0.02]]
    assert isinstance(calls[0], list)


def test_bucket_report_exact_dict():
    wr = pd.Series([0.1, 0.2, -0.05, 0.0], index=range(4))
    mask = pd.Series([True, False, True, False], index=range(4))
    expected_sharpe = round(_expected_sharpe([0.1, -0.05]), 4)
    assert mod._bucket_report("b", mask, wr) == {
        "bucket": "b",
        "sessions": 2,
        "share_sessions": 0.5,
        "share_return": 0.2,
        "sharpe": expected_sharpe,
        "mean_daily_ret": 0.025,
    }


def test_bucket_report_empty_bucket():
    wr = pd.Series([0.3, -0.1], index=range(2))
    mask = pd.Series([False, False], index=range(2))
    assert mod._bucket_report("b", mask, wr) == {
        "bucket": "b",
        "sessions": 0,
        "share_sessions": 0.0,
        "share_return": 0.0,
        "sharpe": None,
        "mean_daily_ret": None,
    }


def test_bucket_report_zero_total_with_nonzero_sub():
    wr = pd.Series([0.1, -0.1, 0.05, -0.05], index=range(4))
    mask = pd.Series([True, True, False, False], index=range(4))
    r = mod._bucket_report("b", mask, wr)
    assert r["share_return"] is None
    assert r["sharpe"] == 0.0
    assert r["mean_daily_ret"] == 0.0


def test_bucket_report_negative_total():
    wr = pd.Series([-0.2, -0.1, 0.5], index=range(3))
    mask = pd.Series([True, True, False], index=range(3))
    r = mod._bucket_report("b", mask, wr)
    assert r["share_return"] == -1.5
    assert r["share_sessions"] == 0.6667
    assert r["sharpe"] == round(_expected_sharpe([-0.2, -0.1]), 4)
    assert r["mean_daily_ret"] == -0.15


def test_bucket_report_constant_sub_sharpe_none():
    wr = pd.Series([0.02, 0.02, 0.01], index=range(3))
    mask = pd.Series([True, True, False], index=range(3))
    r = mod._bucket_report("b", mask, wr)
    assert r["sharpe"] is None
    assert r["share_return"] == 0.8
    assert r["mean_daily_ret"] == 0.02


def test_bucket_report_rounding():
    wr = pd.Series([0.1234567, 0.0, 0.05], index=range(3))
    mask = pd.Series([True, True, False], index=range(3))
    r = mod._bucket_report("b", mask, wr)
    assert r["mean_daily_ret"] == round((0.1234567 + 0.0) / 2, 6)
    assert r["mean_daily_ret"] == 0.061728
    assert r["sharpe"] == round(_expected_sharpe([0.1234567, 0.0]), 4)
    assert r["share_return"] == round(0.1234567 / 0.1734567, 4)


def test_bucket_report_mask_aligns_by_index_labels():
    wr = pd.Series([10.0, 20.0, 30.0], index=[10, 20, 30])
    mask = pd.Series([True, False, False], index=[30, 20, 10])
    r = mod._bucket_report("b", mask, wr)
    assert r["sessions"] == 1
    assert r["share_sessions"] == 0.3333
    assert r["share_return"] == 0.5
    assert r["mean_daily_ret"] == 30.0
    assert r["sharpe"] is None


_BUCKET_NAMES = {
    "regime_risk_on",
    "regime_risk_off",
    "exposure_full",
    "exposure_cash",
    "vol_q1",
    "vol_q4",
    "first_half",
    "second_half",
}


def _bucket_rows(out):
    rows = {}
    for line in out.splitlines():
        parts = line.split()
        if parts and parts[0] in _BUCKET_NAMES:
            rows[parts[0]] = parts
    return rows


def _install_fake_state(monkeypatch, tmp_path, rows, persistence):
    captured = {}

    class FakeState:
        run_history = rows

        @classmethod
        def from_yaml(cls, path):
            captured["state_path"] = path
            return cls()

    monkeypatch.setattr(mod, "PaperTradingState", FakeState)
    fake_state_path = tmp_path / "paper_trading_state.yaml"
    monkeypatch.setattr(mod, "STATE_PATH", fake_state_path)

    def fake_persistence(dates, returns):
        captured["dates"] = list(dates)
        captured["returns"] = list(returns)
        return persistence

    monkeypatch.setattr(mod, "sharpe_persistence", fake_persistence)
    return captured, fake_state_path


def test_main_sorts_windows_and_bucket_boundaries(monkeypatch, tmp_path, capsys):
    start = date(2026, 1, 1)
    rows = []
    for i in range(70):
        if i < 7:
            rows.append(
                {
                    "date": (start + timedelta(days=i)).isoformat(),
                    "daily_return": 5.0,
                    "vol_scale": 9.0,
                    "regime_exposure": 0.0,
                    "n_positions": 0,
                }
            )
            continue
        j = i - 7
        regime, n_positions = 0.0, 2
        if j == 0:
            regime, n_positions = 0.8, 4
        elif j == 1:
            regime, n_positions = 0.5, 3
        elif j == 2:
            regime, n_positions = 0.49, 0
        elif j == 3:
            regime, n_positions = 0.51, -1
        rows.append(
            {
                "date": (start + timedelta(days=i)).isoformat(),
                "daily_return": -0.004 if j % 3 == 0 else 0.01,
                "vol_scale": [0.5, 1.0, 1.5, 2.0][j % 4],
                "regime_exposure": regime,
                "n_positions": n_positions,
            }
        )
    series = [(start + timedelta(days=i), i / 3) for i in range(12)]
    series[3] = (series[3][0], None)
    captured, fake_state_path = _install_fake_state(
        monkeypatch, tmp_path, list(reversed(rows)), {"series": series}
    )

    assert mod.main() == 0
    out = capsys.readouterr().out
    assert captured["state_path"] == fake_state_path
    assert captured["dates"][0] == pd.Timestamp("2026-01-01")
    assert captured["dates"][-1] == pd.Timestamp("2026-03-11")
    assert captured["dates"] == sorted(captured["dates"])
    assert captured["returns"][:7] == [5.0] * 7
    assert "window: 2026-01-08 .. 2026-03-11 (63 sessions)" in out
    assert "window cumulative return: 0.336000" in out
    assert "window rolling-63d Sharpe: 12.7263" in out
    expected_tail = {
        "2026-01-03": 0.6667,
        "2026-01-05": 1.3333,
        "2026-01-06": 1.6667,
        "2026-01-07": 2.0,
        "2026-01-08": 2.3333,
        "2026-01-09": 2.6667,
        "2026-01-10": 3.0,
        "2026-01-11": 3.3333,
        "2026-01-12": 3.6667,
    }
    assert f"tail series: {expected_tail}" in out
    rows_by_bucket = _bucket_rows(out)
    assert rows_by_bucket["regime_risk_on"][1] == "2"
    assert rows_by_bucket["regime_risk_off"][1] == "61"
    assert rows_by_bucket["exposure_full"][1] == "1"
    assert rows_by_bucket["exposure_cash"][1] == "2"
    assert rows_by_bucket["vol_q1"][1] == "16"
    assert rows_by_bucket["vol_q4"][1] == "15"
    assert rows_by_bucket["first_half"][1] == "31"
    assert rows_by_bucket["second_half"][1] == "32"
    assert "largest |share_return| bucket: 1.0238" in out
    assert "concentrated (single bucket > 50% of window return): True" in out
    assert "falsification (broad, unattributable decline): False" in out


def test_main_zero_window_return_not_concentrated(monkeypatch, tmp_path, capsys):
    start = date(2026, 1, 1)
    rows = [
        {
            "date": (start + timedelta(days=i)).isoformat(),
            "daily_return": 0.0,
            "vol_scale": [0.5, 1.0, 1.5, 2.0][i % 4],
            "regime_exposure": 0.0,
            "n_positions": 2,
        }
        for i in range(63)
    ]
    _install_fake_state(monkeypatch, tmp_path, rows, {"series": []})

    assert mod.main() == 0
    out = capsys.readouterr().out
    assert "window cumulative return: 0.000000" in out
    assert "window rolling-63d Sharpe: nan" in out
    assert "tail series: {}" in out
    assert _bucket_rows(out)["regime_risk_on"][3] == "None"
    assert "largest |share_return| bucket: None" in out
    assert "concentrated (single bucket > 50% of window return): False" in out
    assert "falsification (broad, unattributable decline): True" in out


def test_main_short_history_window_and_halves(monkeypatch, tmp_path, capsys):
    start = date(2026, 2, 1)
    returns = [0.01, -0.01, 0.02, 0.0, 0.03]
    rows = [
        {
            "date": (start + timedelta(days=i)).isoformat(),
            "daily_return": returns[i],
            "vol_scale": [0.2, 0.4, 0.6, 0.8, 1.0][i],
            "regime_exposure": 0.0,
            "n_positions": 1,
        }
        for i in range(5)
    ]
    persistence = {
        "series": [(pd.Timestamp("2026-02-04"), 1.23456), (pd.Timestamp("2026-02-05"), None)]
    }
    _install_fake_state(monkeypatch, tmp_path, list(reversed(rows)), persistence)

    assert mod.main() == 0
    out = capsys.readouterr().out
    assert "window: 2026-02-01 .. 2026-02-05 (5 sessions)" in out
    assert "tail series: {'2026-02-04': 1.2346}" in out
    rows_by_bucket = _bucket_rows(out)
    assert rows_by_bucket["first_half"][1] == "2"
    assert rows_by_bucket["second_half"][1] == "3"
