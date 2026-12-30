"""Cycle 950 erratum 001: the Cycle-950 commoditytrend_001 record is immutable.

The erratum (`research/experiments/commoditytrend_001_evaluation_erratum_001.md`)
corrects the scope of the benchmark-relative excess and the post-2010 sub-period,
the trade-count convention, the gross-capture formula and the missing required
diagnostics of the Cycle-950 record. It does not edit the frozen tool or its
published record; the correction is carried by the erratum.

The tests pin that arrangement:

* the erratum exists and states the published and the measured figures side by
  side;
* the frozen tool and the published record are byte-identical to the Cycle-950
  commit (skipped when the git history is unavailable);
* the measured figures in the erratum still agree with the erratum tool's own
  payload, and the verdict is unchanged.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(REPO_ROOT / "research") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "research"))

import commoditytrend_001_erratum_001 as err

ERRATUM = (
    REPO_ROOT / "research" / "experiments" / "commoditytrend_001_evaluation_erratum_001.md"
)
CYCLE_COMMIT = "3cd16ad"
FROZEN_ARTIFACTS = [
    "research/commoditytrend_001_evaluation.py",
    "research/experiments/commoditytrend_001_evaluation.md",
    "research/reports/commoditytrend_001_evaluation.md",
]


@pytest.fixture(scope="module")
def payload() -> dict:
    close = err.load_close()
    return err.corrected_payload(close)


def _git_show(path: str) -> bytes | None:
    result = subprocess.run(
        ["git", "show", f"{CYCLE_COMMIT}:{path}"],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
        timeout=120,
    )
    if result.returncode != 0:
        return None
    return result.stdout


def test_the_erratum_exists_and_states_both_figures():
    assert ERRATUM.exists(), "the erratum must exist"
    text = ERRATUM.read_text()
    for published, measured in (
        ("-0.034207", "0.051181"),   # full-sample vs out-of-sample excess
        ("0.654828", "0.648751"),     # rough vs pre-registered capture
        ("62", "34"),                 # days with turnover vs held-set changes
        ("-0.000566", "-0.000487"),  # full-sample vs out-of-sample CI low
        ("0.000274", "0.000934"),     # full-sample vs out-of-sample CI high
    ):
        assert published in text, published
        assert measured in text, measured


def test_the_frozen_artifacts_are_byte_identical_to_the_cycle_commit():
    for path in FROZEN_ARTIFACTS:
        committed = _git_show(path)
        if committed is None:
            pytest.skip(f"git history for {CYCLE_COMMIT} is not available")
        assert (REPO_ROOT / path).read_bytes() == committed, (
            f"{path} was edited in place after commit {CYCLE_COMMIT}; "
            "the correction belongs in the erratum, not in the published record"
        )


def test_the_measured_figures_agree_with_the_erratum_tool(payload):
    assert payload["close_start"] == "2010-06-02"
    assert payload["n_folds_traded"] == 12
    assert payload["n_folds_bday"] == 12
    assert payload["gate_pass"] is True
    assert payload["oos_excess_ann"] == pytest.approx(0.051181, abs=1e-5)
    assert payload["oos_ci_low"] == pytest.approx(-0.000487, abs=1e-5)
    assert payload["oos_ci_high"] == pytest.approx(0.000934, abs=1e-5)
    assert payload["capture_median"] == pytest.approx(0.648751, abs=1e-5)
    assert payload["capture_n"] == 75
    assert payload["oos_held_set_changes"] == 34
    assert payload["oos_turnover_units_yr"] == pytest.approx(1.1378, abs=1e-3)
    assert payload["oos_cost_drag_ann"] == pytest.approx(0.000341, abs=1e-5)
    assert payload["wf_mean_oos_sharpe"] == pytest.approx(0.294913, abs=1e-5)
    assert payload["positive_fold_rate"] == pytest.approx(0.6667, abs=1e-3)
    assert payload["per_asset_oos"]["GLD"] == pytest.approx(0.1939, abs=1e-3)
    assert payload["per_asset_oos"]["UNG"] == pytest.approx(-0.1414, abs=1e-3)
    assert payload["band"][0.004]["mean_excess_ann"] == pytest.approx(0.047181, abs=1e-5)
    assert payload["band"][0.0085]["mean_excess_ann"] == pytest.approx(0.042681, abs=1e-5)


def test_the_verdict_is_unchanged_by_the_erratum(payload):
    assert payload["label"] == "Rejected/Failed"
    assert set(payload["fired"]) == {"wf_mean_oos_sharpe", "benchmark_relative_excess_ci", "fold_or_trade_gate"}
    assert "no_post_2010_excess" not in payload["fired"]
    assert "gross_capture_below_cost_hurdle" not in payload["fired"]
    assert "expense_ratio_band" not in payload["fired"]


def test_sha256_file_empty(tmp_path):
    p = tmp_path / "empty.bin"
    p.write_bytes(b"")
    assert err.sha256_file(p) == hashlib.sha256(b"").hexdigest()


def test_sha256_file_known_content(tmp_path):
    p = tmp_path / "known.bin"
    content = b"commoditytrend erratum 001 test vector"
    p.write_bytes(content)
    assert err.sha256_file(p) == hashlib.sha256(content).hexdigest()


def test_sha256_file_multichunk(tmp_path):
    p = tmp_path / "big.bin"
    chunk = b"x" * (1 << 20)
    data = chunk + chunk + b"tail"
    p.write_bytes(data)
    assert err.sha256_file(p) == hashlib.sha256(data).hexdigest()


def test_sha256_file_directory_fail_closed(tmp_path):
    d = tmp_path / "adir"
    d.mkdir()
    with pytest.raises(IsADirectoryError):
        err.sha256_file(d)


def test_load_close_returns_expected_frame():
    close = err.load_close()
    assert list(close.columns) == ["DBC", "BNO", "UNG", "GLD"]
    assert len(close) > 0
    assert close.index.tz is not None


def test_oos_mask_has_true_values():
    close = err.load_close()
    mask, splits = err.oos_mask(close)
    assert mask.shape == (len(close),)
    assert bool(mask.any()), "OOS mask should cover at least some sessions"
    assert len(splits) > 0


def test_main_runs_and_emits_sections(capsys):
    rc = err.main(None)
    assert rc == 0
    captured = capsys.readouterr()
    for section in (
        "OVERALL:",
        "VERDICT|",
        "FROZEN_CONDITIONS_FIRED_CORRECTED|",
        "DATA_GATE|",
        "WF|",
        "EXCESS_OOS|",
        "CAPTURE_OOS|",
        "TURNOVER_OOS|",
        "PER_ASSET_OOS|",
        "BAND|",
        "FROZEN_ARTIFACTS_UNCHANGED|",
    ):
        assert section in captured.out, section


def test_frozen_artifacts_unchanged_missing_file(monkeypatch):
    monkeypatch.setattr(err, "FROZEN_ARTIFACTS", ["research/does_not_exist.md"])
    unchanged, problems = err.frozen_artifacts_unchanged()
    assert unchanged is False
    assert any("missing" in p for p in problems)
