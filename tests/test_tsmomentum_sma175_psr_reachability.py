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
