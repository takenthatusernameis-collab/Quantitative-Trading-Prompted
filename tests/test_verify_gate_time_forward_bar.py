"""Regression test: verify_gate_time_forward_bar.py exercises the FORWARD path.

verify_monday_extension_path.py (inv339) exercises the extension against the
COMMITTED cache's own max date, which is a backward replay: the target session
is already in the past relative to the pinned clock. That proves the active
write path, but it does NOT prove the exact scenario the real gate release
will face.

verify_gate_time_forward_bar.py instead simulates a gate release for the next
NYSE session after the committed state's last_run_date: clock pinned at 22:00
UTC on that session's own date, canonical state left at last_run_date, and a
synthetic forward bar appended to scratch copies of the committed raw cache.
The target skips market holidays (2027-01-01 is a NYSE holiday), so the
synthetic bar always targets a real session. The active write path is
therefore exercised against a FORWARD bar that the live fetch will return once
the target session closes, with the canonical state, data/raw, and tracked
report all verified untouched.
"""
import hashlib
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import research.verify_gate_time_forward_bar as mod

SCRIPT = ROOT / "research" / "verify_gate_time_forward_bar.py"
STATE_PATH = ROOT / "data" / "processed" / "paper_trading_state.yaml"
REPORT_PATH = ROOT / "research" / "reports" / "paper_trading_rolling.md"
RAW_DIR = ROOT / "data" / "raw"
TZ = ZoneInfo("America/New_York")


def _load_state() -> dict:
    with open(ROOT / "config" / "paper_trading_config.yaml") as fh:
        cfg = yaml.safe_load(fh) or {}
    state_path = Path(cfg.get("state_path", "data/processed/paper_trading_state.yaml"))
    state_path = state_path if state_path.is_absolute() else ROOT / state_path
    with open(state_path) as fh:
        return yaml.safe_load(fh) or {}


def _expected_target() -> str:
    """Next NYSE session after the committed state's last_run_date.

    Uses the same holiday-aware resolution as the verifier so the subprocess
    scenario always targets a real session (2027-01-01 is a NYSE holiday).
    """
    last = pd.Timestamp(_load_state()["last_run_date"])
    return mod.resolve_target_date(last).strftime("%Y-%m-%d")


def _hashes():
    state = hashlib.sha256(STATE_PATH.read_bytes()).hexdigest()
    report = hashlib.sha256(REPORT_PATH.read_bytes()).hexdigest()
    raw = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(RAW_DIR.glob("*.parquet"))
    }
    return state, report, raw


def test_gate_time_forward_bar_passes_and_is_side_effect_free():
    state_before, report_before, raw_before = _hashes()
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        text=True,
        timeout=600,
        cwd=str(ROOT),
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "RESULT: PASS" in result.stdout
    # The script prints the raw result dict and the post-write state; the
    # extension metrics are asserted there rather than on labeled lines.
    assert f"'target': '{_expected_target()}'" in result.stdout
    assert "'sessions_extended': 1" in result.stdout
    assert "'state_writes': 1" in result.stdout
    assert "canonical state hash unchanged: True" in result.stdout
    assert "tracked report hash unchanged: True" in result.stdout

    state_after, report_after, raw_after = _hashes()
    assert state_after == state_before, "canonical paper_trading_state.yaml changed"
    assert report_after == report_before, "tracked paper_trading_rolling.md changed"
    assert raw_after == raw_before, "canonical data/raw cache changed"


def test_gate_time_forward_bar_targets_next_session():
    """The synthetic scenario advances the canonical state to the next trading
    session after last_run_date, i.e. the gate-release target session the live
    run would extend into next."""
    target = _expected_target()
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        text=True,
        timeout=600,
        cwd=str(ROOT),
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"'target': '{target}'" in result.stdout
    assert f"new last_run_date: {target}" in result.stdout


# --- Synthetic unit tests (no canonical cache/state/report read or write) ---


@pytest.fixture(autouse=True)
def _restore_module_globals():
    saved = (mod.TARGET_DATE, mod.FIXED_NOW)
    yield
    mod.TARGET_DATE, mod.FIXED_NOW = saved


def _synthetic_raw_frame(base: float) -> pd.DataFrame:
    idx = pd.DatetimeIndex(
        ["2026-12-09 00:00:00+00:00", "2026-12-10 00:00:00+00:00"]
    )
    return pd.DataFrame(
        {
            "Open": [base, base + 1],
            "High": [base + 2, base + 3],
            "Low": [base - 1, base],
            "Close": [base + 0.5, base + 1.5],
            "Volume": [1000.0, 2000.0],
        },
        index=idx,
    )


def test_module_constants_frozen_defaults():
    assert mod.TARGET_DATE is None
    assert mod.FIXED_NOW == datetime(2026, 11, 9, 22, 0, 0, tzinfo=UTC)
    assert mod.TZ == ZoneInfo("America/New_York")
    assert mod.STATE_PATH.name == "paper_trading_state.yaml"
    assert mod.REPORT_PATH.name == "paper_trading_rolling.md"
    assert mod.STATE_PATH.parent.name == "processed"
    assert mod.REPORT_PATH.parent.name == "reports"


def test_resolve_target_date_skips_new_year_holiday():
    """Regression pin for the 2027-01-01 gate holiday.

    The weekend-only next_session bound from 2026-12-31 is 2027-01-01 (New
    Year's Day), so the verifier must walk past it to the next real session
    (2027-01-04) instead of treating the legitimate holiday_hold as a failure.
    """
    last = pd.Timestamp("2026-12-31")
    weekend_bound = last.normalize() + pd.Timedelta(days=1)
    while weekend_bound.weekday() >= 5:
        weekend_bound += pd.Timedelta(days=1)
    assert weekend_bound.strftime("%Y-%m-%d") == "2027-01-01"
    resolved = mod.resolve_target_date(last)
    assert resolved.strftime("%Y-%m-%d") == "2027-01-04"
    assert resolved != weekend_bound


def test_build_synthetic_frame_appends_forward_bar_and_skips_vix(
    tmp_path, monkeypatch
):
    raw_dir = tmp_path / "data" / "raw"
    raw_dir.mkdir(parents=True)
    _synthetic_raw_frame(100.0).to_parquet(raw_dir / "AAA.parquet")
    _synthetic_raw_frame(200.0).to_parquet(raw_dir / "BBB.parquet")
    _synthetic_raw_frame(9999.0).to_parquet(raw_dir / "^VIX.parquet")
    monkeypatch.setattr(mod, "ROOT", tmp_path)
    monkeypatch.setattr(mod, "TARGET_DATE", "2026-12-11")

    synth = mod.build_synthetic_frame(pd.Timestamp("2026-12-10"), pd.Timestamp("2026-12-11"))

    assert synth.shape[0] == 3
    assert synth.index.max() == pd.Timestamp("2026-12-11 00:00:00+00:00")
    assert list(synth.index) == sorted(synth.index)
    fields = set(synth.columns.get_level_values(0))
    assert fields == {"Open", "High", "Low", "Close", "Volume"}
    symbols = set(synth.columns.get_level_values(1))
    assert symbols == {"AAA", "BBB"}
    # Forward bar is exactly 1.005x the last committed row, per field/symbol.
    last = synth.iloc[-2]
    fwd = synth.iloc[-1]
    pd.testing.assert_series_equal(fwd, last * 1.005, check_names=False)
    assert fwd[("Close", "AAA")] == pytest.approx(101.5 * 1.005)
    assert fwd[("Close", "BBB")] == pytest.approx(201.5 * 1.005)
    assert fwd[("Volume", "AAA")] == pytest.approx(2000.0 * 1.005)


def test_sandboxed_config_redirects_outputs_and_preserves_other_keys(
    tmp_path, monkeypatch
):
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir(parents=True)
    (cfg_dir / "paper_trading_config.yaml").write_text(
        yaml.safe_dump(
            {
                "output_dir": "data/processed/paper_trading",
                "report_path": "research/reports/paper_trading_rolling.md",
                "universe": ["SPY"],
                "history_start": "2020-01-01",
            }
        )
    )
    seen = {}

    class FakeConfig:
        @classmethod
        def from_paper_config_yaml(cls, path):
            loaded = yaml.safe_load(Path(path).read_text()) or {}
            seen["path"] = Path(path)
            seen["loaded"] = loaded
            return SimpleNamespace(
                output_dir=loaded.get("output_dir"),
                report_path=loaded.get("report_path"),
            )

    monkeypatch.setattr(mod, "ROOT", tmp_path)
    monkeypatch.setattr(mod, "PaperTradingConfig", FakeConfig)
    try:
        cfg, tmp = mod.sandboxed_config()
    finally:
        pass
    try:
        assert cfg.output_dir == str(tmp / "paper_trading")
        assert cfg.report_path == str(tmp / "report.md")
        assert seen["path"] == tmp / "paper_trading_config.yaml"
        assert seen["path"].is_file()
        assert seen["loaded"]["universe"] == ["SPY"]
        assert seen["loaded"]["history_start"] == "2020-01-01"
        assert seen["loaded"]["output_dir"] == str(tmp / "paper_trading")
        assert seen["loaded"]["report_path"] == str(tmp / "report.md")
        # Original config on disk is untouched.
        orig = yaml.safe_load(
            (cfg_dir / "paper_trading_config.yaml").read_text()
        )
        assert orig["output_dir"] == "data/processed/paper_trading"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _fake_state_class(states):
    queue = list(states)

    class FakeState:
        @classmethod
        def from_yaml(cls, path):
            return queue.pop(0)

    return FakeState


def _run_main_scenario(
    tmp_path,
    monkeypatch,
    *,
    result_overrides=None,
    mutate_report=False,
    after_last="2026-12-11",
    raise_exc=False,
):
    state_path = tmp_path / "paper_trading_state.yaml"
    report_path = tmp_path / "paper_trading_rolling.md"
    state_path.write_bytes(b"canonical-state")
    report_path.write_bytes(b"canonical-report")
    sandbox_tmp = tmp_path / "sandbox"
    sandbox_tmp.mkdir()
    cfg = SimpleNamespace(output_dir=str(sandbox_tmp), report_path=str(sandbox_tmp))

    before_state = SimpleNamespace(last_run_date="2026-12-10", current_nav=100.0)
    after_state = SimpleNamespace(last_run_date=after_last, current_nav=100.5)
    monkeypatch.setattr(mod, "STATE_PATH", state_path)
    monkeypatch.setattr(mod, "REPORT_PATH", report_path)
    monkeypatch.setattr(
        mod, "PaperTradingState", _fake_state_class([before_state, after_state])
    )
    seen_next = {}

    def fake_next(last, tz=None):
        seen_next["last"] = last
        seen_next["tz"] = tz
        return pd.Timestamp("2026-12-11")

    monkeypatch.setattr(mod.ext, "next_trading_session", fake_next)
    dummy_synth = pd.DataFrame(
        {"Close": [1.0]},
        index=pd.DatetimeIndex(["2026-12-11 00:00:00+00:00"]),
    )
    monkeypatch.setattr(mod, "build_synthetic_frame", lambda last, target: dummy_synth)
    monkeypatch.setattr(mod, "sandboxed_config", lambda: (cfg, sandbox_tmp))

    result = {
        "target": "2026-12-11",
        "sessions_extended": 1,
        "state_writes": 1,
        "nav_before": 100.0,
        "nav_after": 100.5,
    }
    if result_overrides:
        result.update(result_overrides)
    seen_run = {}

    def fake_run(config, path, now, fetch, close_hour=None, tz=None):
        seen_run["config"] = config
        seen_run["path"] = path
        seen_run["now"] = now
        seen_run["fetched_max"] = fetch("2026-12-11").index.max()
        seen_run["close_hour"] = close_hour
        seen_run["tz"] = tz
        Path(path).write_bytes(b"extended-state")  # main must leave canonical untouched
        if raise_exc:
            raise RuntimeError("boom-run-extension")
        if mutate_report:
            report_path.write_bytes(b"mutated-report")
        return dict(result)

    monkeypatch.setattr(mod.ext, "run_extension", fake_run)
    rc = mod.main()
    return rc, state_path, report_path, seen_next, seen_run


def test_main_success_leaves_canonical_state_untouched(tmp_path, monkeypatch):
    """The extension writes to a scratch copy, so run_extension must never
    receive the canonical path and the canonical must remain byte-identical;
    no backup/restore of the canonical is needed or performed."""
    rc, state_path, report_path, seen_next, seen_run = _run_main_scenario(
        tmp_path, monkeypatch
    )
    assert rc == 0
    assert seen_next["last"] == pd.Timestamp("2026-12-10")
    assert seen_next["tz"] == mod.TZ
    # main() sandboxes the state to <sandbox>/state.yaml and must never hand
    # the canonical path to the writer (a regression here would risk writing
    # the canonical state directly).
    scratch_state = tmp_path / "sandbox" / "state.yaml"
    assert seen_run["path"] == scratch_state
    assert seen_run["path"] != state_path
    assert seen_run["now"] == datetime(2026, 12, 11, 22, 0, 0, tzinfo=UTC)
    assert seen_run["close_hour"] == 16
    assert seen_run["tz"] == mod.TZ
    assert seen_run["fetched_max"] == pd.Timestamp("2026-12-11 00:00:00+00:00")
    # Canonical state/report untouched (never written, not restored from backup).
    assert state_path.read_bytes() == b"canonical-state"
    assert report_path.read_bytes() == b"canonical-report"
    assert mod.TARGET_DATE == "2026-12-11"
    assert mod.FIXED_NOW == datetime(2026, 12, 11, 22, 0, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    "overrides",
    [
        {"target": "2026-12-12"},
        {"sessions_extended": 0},
        {"state_writes": 0},
        {"nav_after": 100.0},
    ],
)
def test_main_failure_branches_return_1_and_restore(
    tmp_path, monkeypatch, overrides
):
    rc, state_path, report_path, _, _ = _run_main_scenario(
        tmp_path, monkeypatch, result_overrides=overrides
    )
    assert rc == 1
    assert state_path.read_bytes() == b"canonical-state"
    assert report_path.read_bytes() == b"canonical-report"


def test_main_report_mutation_fails_and_restores_state(tmp_path, monkeypatch):
    rc, state_path, report_path, _, _ = _run_main_scenario(
        tmp_path, monkeypatch, mutate_report=True
    )
    assert rc == 1
    assert state_path.read_bytes() == b"canonical-state"
    assert report_path.read_bytes() == b"mutated-report"


def test_main_written_date_mismatch_fails_and_restores(tmp_path, monkeypatch):
    # Result dict is otherwise a pass, but the re-loaded written state
    # still carries the pre-extension date: the last ok=False branch in
    # main() not covered by the parametrized result overrides above.
    rc, state_path, report_path, _, _ = _run_main_scenario(
        tmp_path, monkeypatch, after_last="2026-12-10"
    )
    assert rc == 1
    assert state_path.read_bytes() == b"canonical-state"
    assert report_path.read_bytes() == b"canonical-report"
    assert not Path(str(state_path) + ".gatebak").exists()


def test_main_run_extension_raise_restores_state_and_cleans_sandbox(
    tmp_path, monkeypatch
):
    # Exception must propagate, but the finally block still has to roll
    # the canonical state back, drop the backup, and remove the sandbox.
    with pytest.raises(RuntimeError, match="boom-run-extension"):
        _run_main_scenario(tmp_path, monkeypatch, raise_exc=True)
    state_path = tmp_path / "paper_trading_state.yaml"
    assert state_path.read_bytes() == b"canonical-state"
    assert not Path(str(state_path) + ".gatebak").exists()
    assert not (tmp_path / "sandbox").exists()


def test_build_synthetic_frame_missing_field_fails_closed(tmp_path, monkeypatch):
    raw_dir = tmp_path / "data" / "raw"
    raw_dir.mkdir(parents=True)
    _synthetic_raw_frame(100.0).drop(columns=["Volume"]).to_parquet(
        raw_dir / "AAA.parquet"
    )
    monkeypatch.setattr(mod, "ROOT", tmp_path)
    monkeypatch.setattr(mod, "TARGET_DATE", "2026-12-11")
    with pytest.raises(KeyError, match="Volume"):
        mod.build_synthetic_frame(pd.Timestamp("2026-12-10"), pd.Timestamp("2026-12-11"))


def test_build_synthetic_frame_sorts_unsorted_input(tmp_path, monkeypatch):
    raw_dir = tmp_path / "data" / "raw"
    raw_dir.mkdir(parents=True)
    frame = _synthetic_raw_frame(100.0).iloc[::-1]  # 12-10 row first
    frame.to_parquet(raw_dir / "AAA.parquet")
    monkeypatch.setattr(mod, "ROOT", tmp_path)
    monkeypatch.setattr(mod, "TARGET_DATE", "2026-12-11")

    synth = mod.build_synthetic_frame(pd.Timestamp("2026-12-10"), pd.Timestamp("2026-12-11"))

    assert list(synth.index) == sorted(synth.index)
    assert synth.index.max() == pd.Timestamp("2026-12-11 00:00:00+00:00")
    # Forward bar scales the chronologically last (2026-12-10) row, not
    # the positionally last row of the unsorted source frame.
    assert synth.iloc[-1][("Close", "AAA")] == pytest.approx(101.5 * 1.005)
    assert synth.iloc[-2][("Close", "AAA")] == pytest.approx(101.5)


def test_build_synthetic_frame_empty_raw_dir_fail_closed(tmp_path, monkeypatch):
    (tmp_path / "data" / "raw").mkdir(parents=True)
    monkeypatch.setattr(mod, "ROOT", tmp_path)
    monkeypatch.setattr(mod, "TARGET_DATE", "2026-12-11")
    with pytest.raises(ValueError, match="No objects to concatenate"):
        mod.build_synthetic_frame(pd.Timestamp("2026-12-10"), pd.Timestamp("2026-12-11"))


def test_build_synthetic_frame_single_row_scales_forward_bar(tmp_path, monkeypatch):
    raw_dir = tmp_path / "data" / "raw"
    raw_dir.mkdir(parents=True)
    single = pd.DataFrame(
        {
            "Open": [100.0],
            "High": [102.0],
            "Low": [99.0],
            "Close": [101.0],
            "Volume": [1000.0],
        },
        index=pd.DatetimeIndex(["2026-12-10 00:00:00+00:00"]),
    )
    single.to_parquet(raw_dir / "AAA.parquet")
    monkeypatch.setattr(mod, "ROOT", tmp_path)
    monkeypatch.setattr(mod, "TARGET_DATE", "2026-12-11")

    synth = mod.build_synthetic_frame(pd.Timestamp("2026-12-10"), pd.Timestamp("2026-12-11"))

    assert synth.shape == (2, 5)
    assert list(synth.index) == [
        pd.Timestamp("2026-12-10 00:00:00+00:00"),
        pd.Timestamp("2026-12-11 00:00:00+00:00"),
    ]
    fwd = synth.iloc[-1]
    committed = synth.iloc[-2]
    pd.testing.assert_series_equal(fwd, committed * 1.005, check_names=False)
    assert fwd[("Close", "AAA")] == pytest.approx(101.0 * 1.005)


def test_sandboxed_config_empty_yaml_yields_only_overrides(tmp_path, monkeypatch):
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir(parents=True)
    (cfg_dir / "paper_trading_config.yaml").write_text("")
    seen = {}

    class FakeConfig:
        @classmethod
        def from_paper_config_yaml(cls, path):
            loaded = yaml.safe_load(Path(path).read_text()) or {}
            seen["loaded"] = loaded
            return SimpleNamespace(
                output_dir=loaded.get("output_dir"),
                report_path=loaded.get("report_path"),
            )

    monkeypatch.setattr(mod, "ROOT", tmp_path)
    monkeypatch.setattr(mod, "PaperTradingConfig", FakeConfig)
    cfg, tmp = mod.sandboxed_config()
    try:
        assert set(seen["loaded"]) == {"output_dir", "report_path"}
        assert cfg.output_dir == str(tmp / "paper_trading")
        assert cfg.report_path == str(tmp / "report.md")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_sandboxed_config_missing_config_fails_closed(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, "ROOT", tmp_path)
    with pytest.raises(FileNotFoundError):
        mod.sandboxed_config()