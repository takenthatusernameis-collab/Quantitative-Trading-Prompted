"""Regression guard for research/tsmomentum_sma175_psr_reachability.py.

That script is the Cycle-921 read-only PSR reachability analysis cited by
``research/reports/tsmomentum_sma175_rolling63_psr_diagnosis_001.md`` (the
cached artifact records a positive gap, observed Sharpe 1.447212 vs the
1.4178 PSR target, but a bootstrap SE of 0.148360 that dominates it). It had
no test coverage at all, so a regression in its required-Sharpe or
sessions-needed closed forms — or in the fail-closed not-attainable branch —
could silently misstate whether PSR>=0.95 is reachable. These tests pin, on
synthetic payloads only (``evaluate`` is monkeypatched; the canonical cache,
state, ``data/raw`` and the network are never touched):

- ``Z_95`` is the 0.95 normal quantile;
- the attainable branch: ``required = target + Z_95*se``,
  ``n_needed = ceil(n0 * ((se*Z_95)/(sr_obs-target))**2)``,
  ``additional = max(0, n_needed - n0)``;
- the not-attainable branch (``sr_obs <= target`` or ``se <= 0``);
- the small-SE edge collapsing to a single total session with 0 additional.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest
from scipy import stats

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research import tsmomentum_sma175_psr_reachability as reach


def _payload(sr_obs: float, se: float, n0: int, target: float) -> dict:
    return {
        "metrics": {
            "full_period_sharpe": sr_obs,
            "sharpe_se": se,
            "track_record_length": n0,
        },
        "psr_target": target,
    }


def _run(monkeypatch, capsys, sr_obs: float, se: float, n0: int, target: float) -> dict[str, str]:
    monkeypatch.setattr(reach, "evaluate", lambda: _payload(sr_obs, se, n0, target))
    assert reach.main() == 0
    out = capsys.readouterr().out
    parsed = {}
    for line in out.splitlines():
        if "|" in line:
            key, _, value = line.partition("|")
            parsed[key] = value
    return parsed


def test_z95_is_the_095_normal_quantile() -> None:
    assert reach.Z_95 == pytest.approx(float(stats.norm.ppf(0.95)), rel=1e-12)
    assert reach.Z_95 == pytest.approx(1.6448536269514722, rel=1e-12)


def test_attainable_branch_matches_closed_form(monkeypatch, capsys) -> None:
    # Published Cycle-921 figures from the diagnosis report.
    sr_obs, se, n0, target = 1.447212, 0.148360, 1000, 1.4178
    parsed = _run(monkeypatch, capsys, sr_obs, se, n0, target)
    required = target + reach.Z_95 * se
    delta = sr_obs - target
    n_needed = math.ceil(n0 * ((se * reach.Z_95) / delta) ** 2)
    assert parsed["ATTAINABLE"] == "YES"
    assert float(parsed["OBSERVED_SHARPE"]) == pytest.approx(sr_obs, abs=1e-6)
    assert float(parsed["SHARPE_SE"]) == pytest.approx(se, abs=1e-6)
    assert float(parsed["REQUIRED_SHARPE_FOR_PSR_0.95"]) == pytest.approx(required, abs=1e-6)
    assert float(parsed["GAP_TO_OBSERVED_SHARPE"]) == pytest.approx(required - sr_obs, abs=1e-6)
    assert int(parsed["TRACK_RECORD_SESSIONS"]) == n0
    assert int(parsed["SESSIONS_NEEDED_TOTAL"]) == n_needed
    assert int(parsed["ADDITIONAL_SESSIONS_NEEDED"]) == max(0, n_needed - n0)


def test_not_attainable_when_observed_not_above_target(monkeypatch, capsys) -> None:
    for sr_obs in (1.4178, 1.20):
        parsed = _run(monkeypatch, capsys, sr_obs, 0.148360, 1000, 1.4178)
        assert parsed["ATTAINABLE"] == "NO"
        assert parsed["SESSIONS_NEEDED_TOTAL"] == "not attainable"
        assert parsed["ADDITIONAL_SESSIONS_NEEDED"] == "not attainable"


@pytest.mark.parametrize("se", [0.0, -0.01])
def test_not_attainable_when_se_nonpositive(monkeypatch, capsys, se: float) -> None:
    parsed = _run(monkeypatch, capsys, 2.0, se, 1000, 1.4178)
    assert parsed["ATTAINABLE"] == "NO"
    assert parsed["SESSIONS_NEEDED_TOTAL"] == "not attainable"
    # required/gap still reported from the closed form even when unreachable.
    required = 1.4178 + reach.Z_95 * se
    assert float(parsed["REQUIRED_SHARPE_FOR_PSR_0.95"]) == pytest.approx(required, abs=1e-6)
    assert float(parsed["GAP_TO_OBSERVED_SHARPE"]) == pytest.approx(required - 2.0, abs=1e-6)


def test_tiny_se_collapses_to_one_total_session(monkeypatch, capsys) -> None:
    parsed = _run(monkeypatch, capsys, 2.4178, 0.001, 1000, 1.4178)
    assert parsed["ATTAINABLE"] == "YES"
    assert int(parsed["SESSIONS_NEEDED_TOTAL"]) == 1
    assert int(parsed["ADDITIONAL_SESSIONS_NEEDED"]) == 0


def test_sessions_needed_grows_with_se(monkeypatch, capsys) -> None:
    small = _run(monkeypatch, capsys, 1.50, 0.10, 500, 1.4178)
    large = _run(monkeypatch, capsys, 1.50, 0.20, 500, 1.4178)
    assert int(large["SESSIONS_NEEDED_TOTAL"]) > int(small["SESSIONS_NEEDED_TOTAL"]) > 500


def test_sessions_needed_grows_with_n0_at_fixed_ratio(monkeypatch, capsys) -> None:
    few = _run(monkeypatch, capsys, 1.50, 0.10, 250, 1.4178)
    many = _run(monkeypatch, capsys, 1.50, 0.10, 1000, 1.4178)
    assert int(many["SESSIONS_NEEDED_TOTAL"]) == pytest.approx(
        4 * int(few["SESSIONS_NEEDED_TOTAL"]), abs=4
    )


def test_main_reads_module_level_z95(monkeypatch, capsys) -> None:
    # main() must use the module global, not a hard-coded 1.6448... literal.
    monkeypatch.setattr(reach, "Z_95", 2.0)
    parsed = _run(monkeypatch, capsys, 2.0, 0.25, 400, 1.0)
    assert parsed["Z_95"] == "2.000000"
    assert float(parsed["REQUIRED_SHARPE_FOR_PSR_0.95"]) == pytest.approx(1.5, abs=1e-6)
    # ratio = 0.25*2.0/(2.0-1.0) = 0.5 -> ceil(400*0.25) = 100 exactly.
    assert int(parsed["SESSIONS_NEEDED_TOTAL"]) == 100
    assert int(parsed["ADDITIONAL_SESSIONS_NEEDED"]) == 0


def test_additional_clamped_at_zero_when_needed_below_track_record(
    monkeypatch, capsys
) -> None:
    # n_needed in (1, n0): attainable YES yet additional clamps to 0, and a
    # comfortably-above-required observed Sharpe yields a negative gap.
    parsed = _run(monkeypatch, capsys, 2.5, 0.05, 1000, 1.4178)
    assert parsed["ATTAINABLE"] == "YES"
    n_needed = int(parsed["SESSIONS_NEEDED_TOTAL"])
    assert 1 < n_needed < 1000
    assert int(parsed["ADDITIONAL_SESSIONS_NEEDED"]) == 0
    assert float(parsed["GAP_TO_OBSERVED_SHARPE"]) < 0.0


def test_output_formatting_exact_strings(monkeypatch, capsys) -> None:
    # PSR_TARGET is printed at 4dp, everything else at 6dp: exact strings.
    parsed = _run(monkeypatch, capsys, 1.447212, 0.148360, 1000, 1.4178)
    assert parsed["PSR_TARGET"] == "1.4178"
    assert parsed["Z_95"] == f"{reach.Z_95:.6f}"
    assert parsed["OBSERVED_SHARPE"] == "1.447212"
    assert parsed["SHARPE_SE"] == "0.148360"


def test_horizon_note_text_both_branches(monkeypatch, capsys) -> None:
    monkeypatch.setattr(reach, "evaluate", lambda: _payload(2.0, 0.25, 400, 1.0))
    assert reach.main() == 0
    attainable_note = capsys.readouterr().out.splitlines()[-1]
    ratio = (0.25 * reach.Z_95) / 1.0
    n_needed = math.ceil(400 * ratio * ratio)
    assert attainable_note == (
        "Attainable at the record's observed mean return and dispersion: "
        f"{n_needed} total sessions ({max(0, n_needed - 400)} additional) needed."
    )
    monkeypatch.setattr(reach, "evaluate", lambda: _payload(1.0, 0.25, 400, 1.0))
    assert reach.main() == 0
    assert capsys.readouterr().out.splitlines()[-1] == (
        "Not attainable: observed Sharpe does not exceed the PSR target."
    )


def test_zero_se_required_equals_target_exactly(monkeypatch, capsys) -> None:
    parsed = _run(monkeypatch, capsys, 2.0, 0.0, 1000, 1.4178)
    assert float(parsed["REQUIRED_SHARPE_FOR_PSR_0.95"]) == pytest.approx(1.4178, abs=1e-9)
    assert parsed["ATTAINABLE"] == "NO"


def test_ceil_boundary_just_below_and_above_integer(monkeypatch, capsys) -> None:
    # Choose se so n0*ratio^2 == 1000 exactly at Z_95 (ratio == 1), then
    # bracket it by 1e-6 relative: ceil must step 1000 -> 1001.
    delta = 1.0
    se_exact = delta / reach.Z_95
    below = _run(monkeypatch, capsys, 2.0, se_exact * (1 - 1e-6), 1000, 1.0)
    above = _run(monkeypatch, capsys, 2.0, se_exact * (1 + 1e-6), 1000, 1.0)
    assert int(below["SESSIONS_NEEDED_TOTAL"]) == 1000
    assert int(above["SESSIONS_NEEDED_TOTAL"]) == 1001


def test_zero_track_record_edge(monkeypatch, capsys) -> None:
    # Pin current degenerate behaviour: n0 == 0 -> ceil(0 * ratio^2) == 0
    # total sessions and 0 additional, still reported attainable.
    parsed = _run(monkeypatch, capsys, 2.0, 0.25, 0, 1.0)
    assert parsed["ATTAINABLE"] == "YES"
    assert int(parsed["SESSIONS_NEEDED_TOTAL"]) == 0
    assert int(parsed["ADDITIONAL_SESSIONS_NEEDED"]) == 0
    assert int(parsed["TRACK_RECORD_SESSIONS"]) == 0


def test_main_ignores_argv_and_evaluates_once(monkeypatch, capsys) -> None:
    calls = []

    def fake_evaluate():
        calls.append(1)
        return _payload(2.0, 0.25, 400, 1.0)

    monkeypatch.setattr(reach, "evaluate", fake_evaluate)
    assert reach.main(["--bogus", "ignored"]) == 0
    assert calls == [1]
    assert capsys.readouterr().out.splitlines()[0].startswith("OBSERVED_SHARPE|")


def test_payload_numeric_coercion(monkeypatch, capsys) -> None:
    # main() coerces via float()/int(): string/float payload values work.
    payload = {
        "metrics": {
            "full_period_sharpe": "2.000000",
            "sharpe_se": "0.250000",
            "track_record_length": 400.9,
        },
        "psr_target": "1.0",
    }
    monkeypatch.setattr(reach, "evaluate", lambda: payload)
    assert reach.main() == 0
    parsed = {}
    for line in capsys.readouterr().out.splitlines():
        if "|" in line:
            key, _, value = line.partition("|")
            parsed[key] = value
    assert int(parsed["TRACK_RECORD_SESSIONS"]) == 400
    assert float(parsed["OBSERVED_SHARPE"]) == pytest.approx(2.0, abs=1e-9)


def test_sessions_needed_shrinks_as_gap_widens(monkeypatch, capsys) -> None:
    narrow = _run(monkeypatch, capsys, 1.45, 0.10, 500, 1.4178)
    wide = _run(monkeypatch, capsys, 1.90, 0.10, 500, 1.4178)
    assert int(wide["SESSIONS_NEEDED_TOTAL"]) < int(narrow["SESSIONS_NEEDED_TOTAL"])
