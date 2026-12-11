import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research import audit_state_aggregates as audit_mod

_nav_series = audit_mod._nav_series
_returns_from_nav = audit_mod._returns_from_nav
audit = audit_mod.audit


def _rh(n, nav_start=100000.0):
    nav = nav_start
    out = []
    for i in range(n):
        nav = nav * (1.0 + (0.001 if i % 2 == 0 else -0.0005))
        out.append({
            "date": f"2026-01-{i+1:02d}",
            "nav": nav,
            "regime_exposure": 0.5 if i < n // 2 else 1.0,
            "vol_scale": 0.8 + 0.01 * i,
            "dd_scale": 0.9 - 0.005 * i,
            "turnover": float(i % 3),
        })
    return out


def _state(rh):
    nav = np.array([r["nav"] for r in rh])
    rets = np.empty_like(nav)
    rets[0] = nav[0] / 100000.0 - 1.0
    rets[1:] = nav[1:] / nav[:-1] - 1.0
    recent = rets[-63:]
    from src.evaluation.sharpe import sharpe_ratio
    cum = np.cumprod(1.0 + recent[-63:])
    peak = np.maximum.accumulate(cum)
    rmd = float((cum / peak - 1.0).min())
    regimes = [r["regime_exposure"] for r in rh]
    rp = 0
    last = None
    for v in reversed(regimes):
        if rp == 0:
            last = v
            rp = 1
        elif v == last:
            rp += 1
        else:
            break
    return {
        "run_history": rh,
        "rolling_sharpe_63d": float(sharpe_ratio(recent)),
        "rolling_max_dd_63d": rmd,
        "regime_persistence_days": int(rp),
        "vol_scale_min": min(r["vol_scale"] for r in rh),
        "vol_scale_max": max(r["vol_scale"] for r in rh),
        "dd_scale_min": min(r["dd_scale"] for r in rh),
        "dd_scale_max": max(r["dd_scale"] for r in rh),
        "turnover_median": float(np.median([r["turnover"] for r in rh])),
        "turnover_p95": float(np.percentile([r["turnover"] for r in rh], 95)),
        "peak_nav": float(nav.max()),
        "max_drawdown": float((nav / np.maximum.accumulate(nav) - 1.0).min()),
    }


def test_nav_series():
    rh = _rh(5)
    assert np.allclose(_nav_series(rh), [r["nav"] for r in rh])


def test_returns_from_nav_first():
    nav = np.array([100000.0, 101000.0])
    r = _returns_from_nav(nav)
    assert r[0] == pytest.approx(0.0)
    assert r[1] == pytest.approx(0.01)


def test_audit_all_match():
    rh = _rh(40)
    st = _state(rh)
    res = audit(st)
    assert res["all_match"] is True
    assert res["mismatches"] == {}
    assert res["sessions"] == 40


def test_audit_detects_mismatch():
    rh = _rh(40)
    st = _state(rh)
    st["peak_nav"] = st["peak_nav"] + 1000.0
    res = audit(st)
    assert res["all_match"] is False
    assert "peak_nav" in res["mismatches"]


def test_audit_min_periods_short():
    rh = _rh(5)
    st = _state(rh)
    res = audit(st)
    assert res["sessions"] == 5
    assert isinstance(res["recomputed"], dict)
