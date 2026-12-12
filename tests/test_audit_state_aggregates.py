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


# --- Extended synthetic coverage (session 16): constants, helper boundaries,
# trailing-63 window semantics, tolerance/int mismatch branches, main(). ---


def _custom_rh(navs, exposures=None, vols=None, dds=None, turnovers=None):
    from datetime import date, timedelta

    n = len(navs)
    exposures = exposures or [1.0] * n
    vols = vols or [1.0] * n
    dds = dds or [1.0] * n
    turnovers = turnovers or [0.0] * n
    start = date(2026, 1, 1)
    return [
        {
            "date": str(start + timedelta(days=i)),
            "nav": float(navs[i]),
            "regime_exposure": float(exposures[i]),
            "vol_scale": float(vols[i]),
            "dd_scale": float(dds[i]),
            "turnover": float(turnovers[i]),
        }
        for i in range(n)
    ]


def test_module_constants_and_paths():
    assert audit_mod.DEFAULT_SHARPE_THRESHOLD == 0.5
    assert audit_mod.DEFAULT_MIN_PERIODS == 20
    assert audit_mod.ROOT == REPO_ROOT
    assert audit_mod.STATE_PATH == (
        REPO_ROOT / "data" / "processed" / "paper_trading_state.yaml"
    )


def test_nav_series_empty_and_coercion():
    empty = _nav_series([])
    assert empty.size == 0
    assert empty.dtype == float
    assert np.allclose(
        _nav_series([{"nav": "100.5"}, {"nav": 200}]), [100.5, 200.0]
    )


def test_returns_from_nav_single_flat_and_closed_form():
    assert _returns_from_nav(np.array([50000.0])) == pytest.approx([-0.5])
    assert _returns_from_nav(
        np.array([100000.0, 110000.0, 99000.0])
    ) == pytest.approx([0.0, 0.1, -0.1])
    assert _returns_from_nav(
        np.array([100000.0, 100000.0, 100000.0])
    ) == pytest.approx([0.0, 0.0, 0.0])


def test_audit_result_shape_and_date_range():
    rh = _rh(5)
    res = audit(_state(rh))
    assert res["date_range"] == f"{rh[0]['date']} -> {rh[-1]['date']}"
    assert res["sessions"] == 5
    assert len(res["recomputed"]) == len(res["stored"]) == 11
    assert set(res["recomputed"]) == {
        "rolling_sharpe_63d",
        "rolling_max_dd_63d",
        "regime_persistence_days",
        "vol_scale_min",
        "vol_scale_max",
        "dd_scale_min",
        "dd_scale_max",
        "turnover_median",
        "turnover_p95",
        "peak_nav",
        "max_drawdown",
    }


def test_audit_trailing63_excludes_early_crash():
    # 70 sessions: 100k, then a -50% drop on day 2, flat thereafter. The
    # crash is outside the trailing 63 returns, so rolling dd/sharpe see
    # only zeros while the full-history max_drawdown keeps the -0.5.
    rh = _custom_rh([100000.0] + [50000.0] * 69)
    res = audit(_state(rh))
    assert res["all_match"] is True
    assert res["recomputed"]["rolling_max_dd_63d"] == pytest.approx(0.0)
    assert res["recomputed"]["rolling_sharpe_63d"] == pytest.approx(0.0)
    assert res["recomputed"]["max_drawdown"] == pytest.approx(-0.5)
    assert res["recomputed"]["peak_nav"] == pytest.approx(100000.0)


def test_audit_hand_computed_aggregates():
    rh = _custom_rh(
        [100000.0] * 5,
        exposures=[0.5, 0.5, 1.0, 1.0, 1.0],
        vols=[0.8, 0.9, 0.7, 1.0, 0.85],
        dds=[0.9, 0.95, 0.85, 1.0, 0.92],
        turnovers=[0.0, 1.0, 2.0, 3.0, 4.0],
    )
    res = audit(_state(rh))
    rec = res["recomputed"]
    assert res["all_match"] is True
    assert rec["regime_persistence_days"] == 3
    assert rec["vol_scale_min"] == pytest.approx(0.7)
    assert rec["vol_scale_max"] == pytest.approx(1.0)
    assert rec["dd_scale_min"] == pytest.approx(0.85)
    assert rec["dd_scale_max"] == pytest.approx(1.0)
    assert rec["turnover_median"] == pytest.approx(2.0)
    assert rec["turnover_p95"] == pytest.approx(3.8)
    # Uniform exposure: persistence spans the whole history.
    rh_uniform = _custom_rh([100000.0] * 5, exposures=[0.5] * 5)
    assert (
        audit(_state(rh_uniform))["recomputed"]["regime_persistence_days"] == 5
    )


def test_audit_float_tolerance_absolute_boundary():
    rh = _rh(40)
    st = _state(rh)
    within = dict(st)
    within["turnover_median"] = st["turnover_median"] + 5e-7
    assert audit(within)["all_match"] is True
    beyond = dict(st)
    beyond["turnover_median"] = st["turnover_median"] + 2e-6
    res = audit(beyond)
    assert res["all_match"] is False
    assert set(res["mismatches"]) == {"turnover_median"}
    assert res["mismatches"]["turnover_median"]["diff"] == pytest.approx(-2e-6)


def test_audit_float_tolerance_relative_boundary():
    # Large stored field: tolerance is max(1e-6, |stored| * 1e-9) ~ 1e-4
    # for a ~100k peak_nav, so 5e-5 passes but 5e-4 fails.
    rh = _rh(40)
    st = _state(rh)
    within = dict(st)
    within["peak_nav"] = st["peak_nav"] + 5e-5
    assert audit(within)["all_match"] is True
    beyond = dict(st)
    beyond["peak_nav"] = st["peak_nav"] + 5e-4
    res = audit(beyond)
    assert res["all_match"] is False
    assert set(res["mismatches"]) == {"peak_nav"}


def test_audit_int_field_exact_with_none_diff():
    rh = _rh(40)
    st = _state(rh)
    bad = dict(st)
    bad["regime_persistence_days"] = st["regime_persistence_days"] + 1
    res = audit(bad)
    assert res["all_match"] is False
    assert set(res["mismatches"]) == {"regime_persistence_days"}
    entry = res["mismatches"]["regime_persistence_days"]
    assert entry["diff"] is None
    assert isinstance(entry["recomputed"], int)
    assert entry["stored"] == entry["recomputed"] + 1


def test_audit_multiple_mismatches_reported_together():
    rh = _rh(40)
    st = _state(rh)
    bad = dict(st)
    bad["peak_nav"] = st["peak_nav"] + 1000.0
    bad["vol_scale_min"] = st["vol_scale_min"] + 0.1
    res = audit(bad)
    assert res["all_match"] is False
    assert set(res["mismatches"]) == {"peak_nav", "vol_scale_min"}


def test_audit_missing_fields_fail_closed():
    st = _state(_rh(5))
    del st["peak_nav"]
    with pytest.raises(KeyError):
        audit(st)
    with pytest.raises(KeyError):
        audit({})


def test_main_exit_codes(monkeypatch, capsys):
    ok = {
        "sessions": 3,
        "date_range": "2026-01-01 -> 2026-01-03",
        "recomputed": {"peak_nav": 1.0},
        "mismatches": {},
        "all_match": True,
    }
    monkeypatch.setattr(audit_mod, "audit", lambda: ok)
    assert audit_mod.main() == 0
    out = capsys.readouterr().out
    assert "all_match: True" in out
    assert "OK:" in out

    bad = dict(ok)
    bad["all_match"] = False
    bad["mismatches"] = {
        "peak_nav": {"recomputed": 1.0, "stored": 2.0, "diff": -1.0}
    }
    monkeypatch.setattr(audit_mod, "audit", lambda: bad)
    assert audit_mod.main() == 1
    out = capsys.readouterr().out
    assert "MISMATCHES:" in out
    assert "peak_nav: recomputed=1.0 stored=2.0 diff=-1.0" in out
