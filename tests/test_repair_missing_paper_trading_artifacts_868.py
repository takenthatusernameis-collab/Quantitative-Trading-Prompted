"""Guards for the 2026-11-02 paper-trading artifact repair (cycle 868).

``research/repair_missing_paper_trading_artifacts_868.py`` reconstructs the
``risk_state_20261102`` artifact whose ``drawdown`` field must be the *session
running* maximum drawdown of the record NAV series up to and including
2026-11-02 -- the same quantity
``research/paper_trading_artifact_reconciliation_audit.py`` re-derives -- and
NOT the all-time ``state.max_drawdown`` (which is deeper, because later
sessions draw down further). The original repair used the all-time value and
produced the one defect now pinned in the audit's ``KNOWN_DEFECTS`` registry
(observed ``-0.06562469374042057`` vs expected ``-0.049857401112321176``).

The repair script had no test coverage, so a regression back to
``state.max_drawdown`` would silently reintroduce that attested defect. These
tests pin the drawdown reconstruction both on a synthetic series (data
independent, proves the algorithm) and against the committed state (proves the
exact repaired value).
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from research import repair_missing_paper_trading_artifacts_868 as repair

STATE_PATH = REPO / "data" / "processed" / "paper_trading_state.yaml"

# The value the live path / audit expects for 2026-11-02, and the stale
# all-time value the original buggy repair wrote (kept as the non-vacuity
# target so a revert to state.max_drawdown fails this test).
EXPECTED_RUNNING_DD = -0.049857401112321176
STALE_ALLTIME_DD = -0.06562469374042057


def _running_drawdown(navs: list[float]) -> np.ndarray:
    series = np.asarray(navs, dtype=float)
    peak = np.maximum.accumulate(series)
    return np.minimum.accumulate(np.minimum(series / peak - 1.0, 0.0))


def _state_with_navs(navs: list[float], target_idx: int) -> dict:
    run_history = []
    for i, nav in enumerate(navs):
        row = {
            "date": repair.TARGET_DATE if i == target_idx else f"2026-10-{i + 1:02d}",
            "nav": nav,
            "vol_scale": 1.0,
            "dd_scale": 1.0,
            "regime_exposure": 0.5,
        }
        run_history.append(row)
    return {"run_history": run_history}


def test_reconstruct_drawdown_is_running_max_not_all_time():
    """On a synthetic series the deeper drawdown is *after* the target date.

    NAV: [100, 120, 90, 130, 80] with the target at index 2 (nav 90).
    Running max drawdown up to the target is 90/120 - 1 = -0.25; the all-time
    maximum drawdown (at index 4, 80/130 - 1) is deeper. The reconstruction
    must return the running value, not the all-time one.
    """
    navs = [100.0, 120.0, 90.0, 130.0, 80.0]
    target_idx = 2
    state = _state_with_navs(navs, target_idx)

    frames = repair.reconstruct(state, {"SPY": 0.0})
    dd = float(frames["risk_state"]["drawdown"].iloc[0])

    running = float(_running_drawdown(navs[: target_idx + 1])[-1])
    alltime = float(np.min(_running_drawdown(navs)))

    assert dd == pytest.approx(running)
    assert dd != pytest.approx(alltime), (
        "reconstruct() returned the all-time max drawdown; it must use the "
        "session running max drawdown"
    )


def test_reconstruct_drawdown_on_committed_state_matches_expected():
    """Against the real committed state the repair yields the expected value."""
    state = yaml.safe_load(STATE_PATH.read_text())
    frames = repair.reconstruct(state, {"SPY": 0.0})
    dd = float(frames["risk_state"]["drawdown"].iloc[0])

    assert dd == pytest.approx(EXPECTED_RUNNING_DD)
    assert dd != pytest.approx(STALE_ALLTIME_DD), (
        "reconstruct() reproduced the stale all-time drawdown; a regression to "
        "state.max_drawdown would reintroduce the attested 2026-11-02 defect"
    )


def test_reconstruct_drawdown_matches_audit_running_drawdown():
    """The repair's drawdown equals the audit's independent re-derivation."""
    state = yaml.safe_load(STATE_PATH.read_text())
    navs = [float(e["nav"]) for e in state["run_history"]]
    target_idx = next(
        i for i, e in enumerate(state["run_history"]) if e["date"] == repair.TARGET_DATE
    )
    audit_running = float(_running_drawdown(navs[: target_idx + 1])[-1])

    frames = repair.reconstruct(state, {"SPY": 0.0})
    dd = float(frames["risk_state"]["drawdown"].iloc[0])

    assert dd == pytest.approx(audit_running)


def test_reconstruct_risk_state_schema_unchanged():
    """The reconstructed risk_state row keeps the live-path schema/values."""
    state = yaml.safe_load(STATE_PATH.read_text())
    row = next(e for e in state["run_history"] if e["date"] == repair.TARGET_DATE)
    frames = repair.reconstruct(state, {"SPY": 0.0})
    rec = frames["risk_state"].iloc[0]

    assert str(rec["date"]) == repair.TARGET_DATE
    assert float(rec["vol_scale"]) == pytest.approx(float(row["vol_scale"]))
    assert float(rec["dd_scale"]) == pytest.approx(float(row["dd_scale"]))
    assert float(rec["exposure"]) == pytest.approx(
        float(row["vol_scale"]) * float(row["regime_exposure"])
    )


# --- Synthetic extensions: constants, load_state, reconstruct frames,
# verify_reconstructability on tmp parquet, simulate_daily_weights seams,
# and main() writing only under a tmp OUTPUT_DIR. ---


def _custom_state(
    navs: list[float],
    target_idx: int,
    *,
    vol_scale: float = 0.8,
    dd_scale: float = 0.9,
    regime_exposure: float = 0.5,
) -> dict:
    state = _state_with_navs(navs, target_idx)
    for row in state["run_history"]:
        row["vol_scale"] = vol_scale
        row["dd_scale"] = dd_scale
        row["regime_exposure"] = regime_exposure
    return state


def test_repair_constants_and_paths_pinned() -> None:
    assert repair.TARGET_DATE == "2026-11-02"
    assert repair.TARGET_CLEAN == "20261102"
    assert repair.ARTIFACTS == ["positions", "regime", "risk_state"]
    assert repair.STATE_PATH == REPO / "data" / "processed" / "paper_trading_state.yaml"
    assert repair.OUTPUT_DIR == REPO / "data" / "processed" / "paper_trading"
    assert repair.CONFIG_PATH == REPO / "config" / "paper_trading_config.yaml"
    assert repair.ROOT == REPO


def test_load_state_roundtrip_and_empty_file(tmp_path, monkeypatch) -> None:
    payload = {"run_history": [{"date": "2026-01-01", "nav": 1.0}]}
    path = tmp_path / "state.yaml"
    path.write_text(yaml.safe_dump(payload))
    monkeypatch.setattr(repair, "STATE_PATH", path)
    assert repair.load_state() == payload

    empty = tmp_path / "empty.yaml"
    empty.write_text("")
    monkeypatch.setattr(repair, "STATE_PATH", empty)
    assert repair.load_state() == {}


def test_reconstruct_positions_frame_schema_and_order() -> None:
    state = _custom_state([100.0], 0)
    frames = repair.reconstruct(state, {"QQQ": 0.25, "SPY": 0.75})
    pos = frames["positions"]
    assert list(pos.columns) == ["symbol", "weight", "date"]
    assert pos["symbol"].tolist() == ["QQQ", "SPY"]  # insertion order preserved
    assert pos["weight"].tolist() == [0.25, 0.75]
    assert set(pos["date"]) == {repair.TARGET_DATE}


def test_reconstruct_positions_empty_weights() -> None:
    state = _custom_state([100.0, 101.0], 1)
    frames = repair.reconstruct(state, {})
    assert len(frames["positions"]) == 0
    # regime/risk frames are still produced for the target row.
    assert len(frames["regime"]) == 1
    assert len(frames["risk_state"]) == 1


def test_reconstruct_regime_frame_spy_nan_and_exposure() -> None:
    state = _custom_state([100.0], 0, regime_exposure=0.37)
    rec = repair.reconstruct(state, {})["regime"].iloc[0]
    assert str(rec["date"]) == repair.TARGET_DATE
    assert pd.isna(rec["spy_price"])  # not stored in run_history; NaN by design
    assert float(rec["regime_exposure"]) == pytest.approx(0.37)


def test_reconstruct_risk_exposure_is_vol_times_regime() -> None:
    state = _custom_state(
        [100.0, 110.0], 1, vol_scale=0.8, dd_scale=0.9, regime_exposure=0.5
    )
    rec = repair.reconstruct(state, {})["risk_state"].iloc[0]
    assert float(rec["vol_scale"]) == pytest.approx(0.8)
    assert float(rec["dd_scale"]) == pytest.approx(0.9)
    assert float(rec["exposure"]) == pytest.approx(0.4)
    assert float(rec["drawdown"]) == pytest.approx(0.0)  # target NAV is the peak


def test_reconstruct_drawdown_monotonic_decline_to_target() -> None:
    state = _custom_state([100.0, 90.0, 81.0], 2)
    rec = repair.reconstruct(state, {})["risk_state"].iloc[0]
    assert float(rec["drawdown"]) == pytest.approx(81.0 / 100.0 - 1.0)


def test_reconstruct_missing_target_fails_closed() -> None:
    state = {"run_history": [{"date": "2026-01-01", "nav": 100.0}]}
    with pytest.raises(StopIteration):
        repair.reconstruct(state, {})


def _write_parquet(tmp_path, name: str, rows: list[dict]) -> None:
    pd.DataFrame(rows).to_parquet(tmp_path / name, index=False)


def _verify_state(tmp_path, monkeypatch) -> dict:
    monkeypatch.setattr(repair, "OUTPUT_DIR", tmp_path)
    return {
        "run_history": [
            {
                "date": "2026-01-01",
                "nav": 100.0,
                "vol_scale": 0.8,
                "dd_scale": 0.9,
                "regime_exposure": 0.5,
            }
        ]
    }


def test_verify_reconstructability_passes_on_matching_tmp_artifacts(
    tmp_path, monkeypatch
) -> None:
    state = _verify_state(tmp_path, monkeypatch)
    _write_parquet(
        tmp_path,
        "regime_20260101.parquet",
        [{"date": "2026-01-01", "regime_exposure": 0.5}],
    )
    _write_parquet(
        tmp_path,
        "risk_state_20260101.parquet",
        [
            {
                "date": "2026-01-01",
                "vol_scale": 0.8,
                "dd_scale": 0.9,
                "exposure": 0.4,
            }
        ],
    )
    # positions artifacts are not state-verifiable and must be ignored here.
    _write_parquet(
        tmp_path, "positions_20260101.parquet", [{"date": "2026-01-01", "weight": 9.9}]
    )
    repair.verify_reconstructability(state)  # must not raise


@pytest.mark.parametrize(
    "kind,rows,message",
    [
        (
            "regime",
            [{"date": "2026-01-01", "regime_exposure": 0.51}],
            "regime_exposure mismatch",
        ),
        (
            "risk_state",
            [
                {
                    "date": "2026-01-01",
                    "vol_scale": 0.81,
                    "dd_scale": 0.9,
                    "exposure": 0.405,
                }
            ],
            "vol_scale mismatch",
        ),
        (
            "risk_state",
            [
                {
                    "date": "2026-01-01",
                    "vol_scale": 0.8,
                    "dd_scale": 0.91,
                    "exposure": 0.4,
                }
            ],
            "dd_scale mismatch",
        ),
        (
            "risk_state",
            [
                {
                    "date": "2026-01-01",
                    "vol_scale": 0.8,
                    "dd_scale": 0.9,
                    "exposure": 0.41,
                }
            ],
            "exposure mismatch",
        ),
    ],
)
def test_verify_reconstructability_fails_closed_on_mismatch(
    tmp_path, monkeypatch, kind, rows, message
) -> None:
    state = _verify_state(tmp_path, monkeypatch)
    _write_parquet(tmp_path, f"{kind}_20260101.parquet", rows)
    with pytest.raises(AssertionError, match=message):
        repair.verify_reconstructability(state)


def test_verify_reconstructability_missing_history_date_fails_closed(
    tmp_path, monkeypatch
) -> None:
    state = _verify_state(tmp_path, monkeypatch)
    _write_parquet(
        tmp_path,
        "regime_20260102.parquet",
        [{"date": "2026-01-02", "regime_exposure": 0.5}],
    )
    with pytest.raises(KeyError):
        repair.verify_reconstructability(state)


def _install_fake_simulation(monkeypatch, daily: pd.DataFrame, universe: list[str]) -> dict:
    calls: dict = {}
    fake = types.ModuleType("src.simulation.paper_trading")

    class _Cfg:
        history_start = "2025-01-01"

        @classmethod
        def from_paper_config_yaml(cls, path):
            calls["config_path"] = path
            return cls()

    _Cfg.universe = universe  # class body cannot capture the enclosing local

    class _Sim:
        pass

    sim = _Sim()
    sim.daily = daily

    def _run(cfg, start, target):
        calls["run_args"] = (start, target)
        return sim

    fake.PaperTradingConfig = _Cfg  # type: ignore[attr-defined]
    fake.run_simulation = _run  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "src.simulation.paper_trading", fake)
    return calls


def test_simulate_daily_weights_uses_last_row_and_omits_missing(
    monkeypatch,
) -> None:
    daily = pd.DataFrame(
        [
            {"weight_SPY": 0.3, "weight_QQQ": 0.1},
            {"weight_SPY": 0.7, "weight_QQQ": 0.2},
        ]
    )
    calls = _install_fake_simulation(monkeypatch, daily, ["SPY", "QQQ", "GLD"])
    weights = repair.simulate_daily_weights("2026-11-02")
    assert weights == {"SPY": 0.7, "QQQ": 0.2}  # last row only; GLD column absent
    assert calls["config_path"] == repair.CONFIG_PATH
    assert calls["run_args"] == ("2025-01-01", "2026-11-02")


def test_simulate_daily_weights_empty_daily_fails_closed(monkeypatch) -> None:
    calls = _install_fake_simulation(
        monkeypatch, pd.DataFrame(columns=["weight_SPY"]), ["SPY"]
    )
    with pytest.raises(RuntimeError, match="no daily rows"):
        repair.simulate_daily_weights("2026-11-02")
    assert calls["run_args"] == ("2025-01-01", "2026-11-02")


def test_main_writes_three_artifacts_only_under_tmp_output(
    tmp_path, monkeypatch, capsys
) -> None:
    state = _custom_state([100.0, 95.0], 1)
    seen: dict = {}

    def _verify(s):
        seen["verified"] = s is state

    monkeypatch.setattr(repair, "load_state", lambda: state)
    monkeypatch.setattr(repair, "verify_reconstructability", _verify)
    monkeypatch.setattr(
        repair, "simulate_daily_weights", lambda d: seen.update(target=d) or {"SPY": 0.5}
    )
    monkeypatch.setattr(repair, "OUTPUT_DIR", tmp_path)

    assert repair.main() == 0
    assert seen == {"verified": True, "target": repair.TARGET_DATE}
    written = sorted(p.name for p in tmp_path.glob("*.parquet"))
    assert written == [
        "positions_20261102.parquet",
        "regime_20261102.parquet",
        "risk_state_20261102.parquet",
    ]
    out = capsys.readouterr().out
    assert f"reconstructed 3 artifacts for {repair.TARGET_DATE}" in out