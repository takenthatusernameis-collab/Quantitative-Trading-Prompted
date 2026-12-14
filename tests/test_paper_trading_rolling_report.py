"""Staleness guard for the committed paper-trading rolling report.

``research/reports/paper_trading_rolling.md`` is a *state-derived* committed
report: its headline cells (days tracked, last run date, current/peak NAV,
drawdown, total return, rolling 63-day Sharpe / max drawdown, regime
persistence, vol/dd scale ranges, turnover) are recomputed from the canonical
paper-trading state every cycle. When the state advances (e.g. the mutating
479 -> 480 post-gate extend) without the report being regenerated, those cells
go stale -- the inv-363-class defect that the sibling state-derived reports
(common_inception, candidate_shortlist, paper_record_raw_coverage) already guard
against with a reproducibility test.

This report had *no* test coverage at all, so a stale committed copy would
survive the entire suite. The guard below recomputes each headline cell from the
committed state and asserts the committed report still matches, failing closed
if it does not.

The report embeds a wall-clock ``**Generated:**`` timestamp, so a byte-identical
re-render guard is not possible; instead each data-driven cell is parsed and
compared numerically at its displayed precision. The guard is read-only: it
never writes the report, never touches ``data/raw`` and never mutates the state.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
STATE_PATH = REPO / "data" / "processed" / "paper_trading_state.yaml"
REPORT_PATH = REPO / "research" / "reports" / "paper_trading_rolling.md"


def _load_state() -> dict:
    with open(STATE_PATH) as fh:
        return yaml.safe_load(fh) or {}


def _grab(pattern: str, text: str, cast=float):
    match = re.search(pattern, text)
    assert match is not None, f"report is missing expected field: {pattern!r}"
    return cast(match.group(1))


_RUN_HISTORY_ROW = re.compile(
    r"^- (\d{4}-\d{2}-\d{2}): NAV=\$([\d,]+\.\d+), "
    r"Ret=(-?[\d.]+)%, Turnover=(-?[\d.]+)%$",
    re.MULTILINE,
)


def _parse_recent_run_history(report_text: str) -> list[tuple[str, float, float, float]]:
    """Parse the state-derived ``## Run History (Recent)`` table.

    The table lists the last five sessions (date, NAV, daily return %, turnover %)
    recomputed from ``state['run_history']`` each cycle, so it goes stale exactly
    like the headline cells when the state advances without a re-render. It was
    previously unchecked by this guard; this parser closes that gap.
    """
    section = re.search(
        r"## Run History \(Recent\)\s*(.*?)(?:\n## |\Z)", report_text, re.DOTALL
    )
    assert section is not None, "report is missing the Run History (Recent) section"
    rows = []
    for match in _RUN_HISTORY_ROW.finditer(section.group(1)):
        nav = float(match.group(2).replace(",", ""))
        rows.append((match.group(1), nav, float(match.group(3)), float(match.group(4))))
    return rows


def _assert_report_matches_state(report_text: str, state: dict) -> None:
    returns = np.asarray(state["cumulative_returns"], dtype=float)

    def close(actual: float, expected: float, tol: float, label: str) -> None:
        assert abs(actual - expected) <= tol, (
            f"{label} is stale: report={actual} state={expected} (tol {tol})"
        )

    days = _grab(r"\*\*Days Tracked:\*\* (\d+)", report_text, int)
    last_run = _grab(r"\*\*Last Run Date:\*\* (\S+)", report_text, str)
    nav = _grab(r"Current NAV \| \$([\d,]+\.\d+)", report_text,
                lambda x: float(x.replace(",", "")))
    peak = _grab(r"Peak NAV \| \$([\d,]+\.\d+)", report_text,
                 lambda x: float(x.replace(",", "")))
    drawdown = _grab(r"Paper Drawdown \| (-?[\d.]+)%", report_text)
    total_return = _grab(r"Total Return \| (-?[\d.]+)%", report_text)
    roll63_sharpe = _grab(r"Rolling 63-day Sharpe:\*\* (-?[\d.]+)", report_text)
    roll63_maxdd = _grab(r"Rolling 63-day Max DD:\*\* (-?[\d.]+)%", report_text)
    regime = _grab(r"Regime Persistence:\*\* (\d+) days", report_text, int)
    vol_lo = _grab(r"vol_scale range:\*\* \[([\d.]+), ", report_text)
    vol_hi = _grab(r"vol_scale range:\*\* \[[\d.]+, ([\d.]+)\]", report_text)
    dd_lo = _grab(r"dd_scale range:\*\* \[([\d.]+), ", report_text)
    dd_hi = _grab(r"dd_scale range:\*\* \[[\d.]+, ([\d.]+)\]", report_text)
    turn_med = _grab(r"Turnover \(median/p95\):\*\* ([\d.]+)% /", report_text)
    turn_p95 = _grab(r"Turnover \(median/p95\):\*\* [\d.]+% / ([\d.]+)%", report_text)

    close(days, len(returns), 0, "Days Tracked")
    assert last_run == state["last_run_date"], (
        f"Last Run Date is stale: report={last_run} state={state['last_run_date']}"
    )
    close(nav, state["current_nav"], 0.005, "Current NAV")
    close(peak, state["peak_nav"], 0.005, "Peak NAV")
    close(drawdown, state["max_drawdown"] * 100.0, 0.005, "Paper Drawdown")
    close(total_return, (float(np.prod(1.0 + returns)) - 1.0) * 100.0, 0.005,
          "Total Return")
    close(roll63_sharpe, state["rolling_sharpe_63d"], 0.00005,
          "Rolling 63-day Sharpe")
    close(roll63_maxdd, state["rolling_max_dd_63d"] * 100.0, 0.005,
          "Rolling 63-day Max DD")
    close(regime, state["regime_persistence_days"], 0, "Regime Persistence")
    close(vol_lo, state["vol_scale_min"], 0.0005, "vol_scale min")
    close(vol_hi, state["vol_scale_max"], 0.0005, "vol_scale max")
    close(dd_lo, state["dd_scale_min"], 0.0005, "dd_scale min")
    close(dd_hi, state["dd_scale_max"], 0.0005, "dd_scale max")
    close(turn_med, state["turnover_median"] * 100.0, 0.005, "Turnover median")
    close(turn_p95, state["turnover_p95"] * 100.0, 0.005, "Turnover p95")

    recent = state["run_history"][-5:]
    rows = _parse_recent_run_history(report_text)
    assert len(rows) == len(recent), (
        f"Run History row count is stale: report={len(rows)} state={len(recent)}"
    )
    for (rep_date, rep_nav, rep_ret, rep_turn), entry in zip(rows, recent):
        assert rep_date == entry["date"], (
            f"Run History date is stale: report={rep_date} state={entry['date']}"
        )
        close(rep_nav, entry["nav"], 0.005, f"Run History NAV {rep_date}")
        close(rep_ret, entry["daily_return"] * 100.0, 0.005,
              f"Run History Ret {rep_date}")
        close(rep_turn, entry["turnover"] * 100.0, 0.005,
              f"Run History Turnover {rep_date}")


def test_committed_rolling_report_matches_state() -> None:
    """The committed rolling report must match the committed state exactly."""
    state = _load_state()
    report_text = REPORT_PATH.read_text()
    _assert_report_matches_state(report_text, state)


def test_guard_detects_stale_days_tracked() -> None:
    """A non-vacuity check: a stale Days Tracked cell must fail closed."""
    state = _load_state()
    report_text = REPORT_PATH.read_text()
    days = _grab(r"\*\*Days Tracked:\*\* (\d+)", report_text, int)
    stale = report_text.replace(f"**Days Tracked:** {days}",
                                f"**Days Tracked:** {days + 1}")
    assert stale != report_text
    with pytest.raises(AssertionError, match="Days Tracked"):
        _assert_report_matches_state(stale, state)


def test_guard_detects_stale_nav() -> None:
    """A non-vacuity check: a stale Current NAV cell must fail closed."""
    state = _load_state()
    stale = re.sub(r"Current NAV \| \$[\d,]+\.\d+",
                   "Current NAV | $1.00", REPORT_PATH.read_text())
    assert stale != REPORT_PATH.read_text()
    with pytest.raises(AssertionError, match="Current NAV"):
        _assert_report_matches_state(stale, state)


def test_guard_detects_stale_run_history_nav() -> None:
    """A non-vacuity check: a stale Run History NAV cell must fail closed."""
    state = _load_state()
    text = REPORT_PATH.read_text()
    stale = re.sub(
        r"(## Run History \(Recent\).*?- \d{4}-\d{2}-\d{2}: NAV=)\$[\d,]+\.\d+",
        r"\g<1>$1.00",
        text,
        count=1,
        flags=re.DOTALL,
    )
    assert stale != text
    with pytest.raises(AssertionError, match="Run History"):
        _assert_report_matches_state(stale, state)


def test_guard_detects_stale_drawdown() -> None:
    """A non-vacuity check: a stale Paper Drawdown cell must fail closed."""
    state = _load_state()
    stale = re.sub(
        r"Paper Drawdown \| -?[\d.]+%",
        "Paper Drawdown | -99.00%",
        REPORT_PATH.read_text(),
    )
    assert stale != REPORT_PATH.read_text()
    with pytest.raises(AssertionError, match="Paper Drawdown"):
        _assert_report_matches_state(stale, state)


def test_guard_detects_stale_rolling_sharpe() -> None:
    """A non-vacuity check: a stale Rolling 63-day Sharpe cell must fail closed."""
    state = _load_state()
    stale = re.sub(
        r"Rolling 63-day Sharpe:\*\* -?[\d.]+",
        "Rolling 63-day Sharpe:** 999.0",
        REPORT_PATH.read_text(),
    )
    assert stale != REPORT_PATH.read_text()
    with pytest.raises(AssertionError, match="Rolling 63-day Sharpe"):
        _assert_report_matches_state(stale, state)


def test_guard_detects_stale_regime_persistence() -> None:
    """A non-vacuity check: a stale Regime Persistence cell must fail closed."""
    state = _load_state()
    stale = re.sub(
        r"Regime Persistence:\*\* \d+ days",
        "Regime Persistence:** 999999 days",
        REPORT_PATH.read_text(),
    )
    assert stale != REPORT_PATH.read_text()
    with pytest.raises(AssertionError, match="Regime Persistence"):
        _assert_report_matches_state(stale, state)


def test_guard_detects_stale_vol_scale_range() -> None:
    """A non-vacuity check: a stale vol_scale range cell must fail closed."""
    state = _load_state()
    stale = re.sub(
        r"vol_scale range:\*\* \[[\d.]+, [\d.]+\]",
        "vol_scale range:** [99.0, 99.0]",
        REPORT_PATH.read_text(),
    )
    assert stale != REPORT_PATH.read_text()
    with pytest.raises(AssertionError, match="vol_scale min"):
        _assert_report_matches_state(stale, state)


def test_guard_detects_missing_run_history_section() -> None:
    """A missing ``## Run History (Recent)`` section must fail closed."""
    state = _load_state()
    text = REPORT_PATH.read_text()
    stale = re.sub(
        r"## Run History \(Recent\).*?(?=\n## |\Z)",
        "",
        text,
        flags=re.DOTALL,
    )
    assert stale != text
    with pytest.raises(AssertionError, match=r"Run History \(Recent\)"):
        _assert_report_matches_state(stale, state)


# --------------------------------------------------------------------------- #
# Corrective invocation 194 extension: remaining headline cells, Run History
# row fields, and the pure parsing helpers (synthetic where possible).
# --------------------------------------------------------------------------- #
def test_guard_detects_stale_last_run_date() -> None:
    state = _load_state()
    stale = re.sub(
        r"\*\*Last Run Date:\*\* \S+", "**Last Run Date:** 1999-01-01",
        REPORT_PATH.read_text(),
    )
    assert stale != REPORT_PATH.read_text()
    with pytest.raises(AssertionError, match="Last Run Date"):
        _assert_report_matches_state(stale, state)


def test_guard_detects_stale_peak_nav() -> None:
    state = _load_state()
    stale = re.sub(
        r"Peak NAV \| \$[\d,]+\.\d+", "Peak NAV | $1.00",
        REPORT_PATH.read_text(),
    )
    assert stale != REPORT_PATH.read_text()
    with pytest.raises(AssertionError, match="Peak NAV"):
        _assert_report_matches_state(stale, state)


def test_guard_detects_stale_total_return() -> None:
    state = _load_state()
    stale = re.sub(
        r"Total Return \| -?[\d.]+%", "Total Return | -99.00%",
        REPORT_PATH.read_text(),
    )
    assert stale != REPORT_PATH.read_text()
    with pytest.raises(AssertionError, match="Total Return"):
        _assert_report_matches_state(stale, state)


def test_guard_detects_stale_rolling_max_dd() -> None:
    state = _load_state()
    stale = re.sub(
        r"Rolling 63-day Max DD:\*\* -?[\d.]+%",
        "Rolling 63-day Max DD:** -99.00%",
        REPORT_PATH.read_text(),
    )
    assert stale != REPORT_PATH.read_text()
    with pytest.raises(AssertionError, match="Rolling 63-day Max DD"):
        _assert_report_matches_state(stale, state)


def test_guard_detects_stale_dd_scale_range() -> None:
    state = _load_state()
    stale = re.sub(
        r"dd_scale range:\*\* \[[\d.]+, [\d.]+\]",
        "dd_scale range:** [99.0, 99.0]",
        REPORT_PATH.read_text(),
    )
    assert stale != REPORT_PATH.read_text()
    with pytest.raises(AssertionError, match="dd_scale min"):
        _assert_report_matches_state(stale, state)


def test_guard_detects_stale_turnover_median() -> None:
    state = _load_state()
    stale = re.sub(
        r"Turnover \(median/p95\):\*\* [\d.]+% / [\d.]+%",
        "Turnover (median/p95):** 99.00% / 99.00%",
        REPORT_PATH.read_text(),
    )
    assert stale != REPORT_PATH.read_text()
    with pytest.raises(AssertionError, match="Turnover median"):
        _assert_report_matches_state(stale, state)


def test_guard_detects_missing_headline_field() -> None:
    state = _load_state()
    stale = re.sub(
        r"\*\*Days Tracked:\*\* \d+\n", "", REPORT_PATH.read_text()
    )
    assert stale != REPORT_PATH.read_text()
    with pytest.raises(AssertionError, match="missing expected field"):
        _assert_report_matches_state(stale, state)


def test_guard_detects_stale_run_history_date() -> None:
    state = _load_state()
    text = REPORT_PATH.read_text()
    stale = re.sub(
        r"(## Run History \(Recent\).*?- )\d{4}-\d{2}-\d{2}",
        r"\g<1>1999-01-01",
        text,
        count=1,
        flags=re.DOTALL,
    )
    assert stale != text
    with pytest.raises(AssertionError, match="Run History date"):
        _assert_report_matches_state(stale, state)


def test_guard_detects_stale_run_history_return() -> None:
    state = _load_state()
    text = REPORT_PATH.read_text()
    stale = re.sub(
        r"(## Run History \(Recent\).*?- \d{4}-\d{2}-\d{2}: "
        r"NAV=\$[\d,]+\.\d+, Ret=)-?[\d.]+%",
        r"\g<1>-99.00%",
        text,
        count=1,
        flags=re.DOTALL,
    )
    assert stale != text
    with pytest.raises(AssertionError, match=r"Run History Ret \d{4}-\d{2}-\d{2}"):
        _assert_report_matches_state(stale, state)


def test_guard_detects_stale_run_history_turnover() -> None:
    state = _load_state()
    text = REPORT_PATH.read_text()
    stale = re.sub(
        r"(## Run History \(Recent\).*?- \d{4}-\d{2}-\d{2}: "
        r"NAV=\$[\d,]+\.\d+, Ret=-?[\d.]+%, Turnover=)-?[\d.]+%",
        r"\g<1>99.00%",
        text,
        count=1,
        flags=re.DOTALL,
    )
    assert stale != text
    with pytest.raises(AssertionError, match=r"Run History Turnover \d{4}-\d{2}-\d{2}"):
        _assert_report_matches_state(stale, state)


def test_guard_detects_missing_run_history_row() -> None:
    state = _load_state()
    rows = _parse_recent_run_history(REPORT_PATH.read_text())
    text = REPORT_PATH.read_text()
    last_date = rows[-1][0]
    stale = text.replace(
        f"- {last_date}: NAV=${rows[-1][1]:,.2f}, "
        f"Ret={rows[-1][2]:.2f}%, Turnover={rows[-1][3]:.2f}%\n",
        "",
        1,
    )
    assert stale != text
    with pytest.raises(AssertionError, match="Run History row count"):
        _assert_report_matches_state(stale, state)


def test_parse_recent_run_history_synthetic_rows() -> None:
    """Comma NAVs, negative returns, and section termination at the next ##."""
    text = (
        "## Run History (Recent)\n\n"
        "- 2026-01-02: NAV=$1,234.50, Ret=-1.25%, Turnover=3.50%\n"
        "- 2026-01-05: NAV=$200.00, Ret=0.00%, Turnover=0.00%\n\n"
        "## Drift Persistence Provenance\n"
        "- 2026-01-06: NAV=$999.00, Ret=9.99%, Turnover=9.99%\n"
    )
    assert _parse_recent_run_history(text) == [
        ("2026-01-02", 1234.50, -1.25, 3.50),
        ("2026-01-05", 200.00, 0.00, 0.00),
    ]


def test_parse_recent_run_history_at_end_of_text() -> None:
    text = (
        "## Run History (Recent)\n"
        "- 2026-01-02: NAV=$10.00, Ret=1.00%, Turnover=2.00%\n"
    )
    assert _parse_recent_run_history(text) == [("2026-01-02", 10.00, 1.00, 2.00)]


def test_grab_casts_and_missing_field_fails_closed() -> None:
    assert _grab(r"NAV \| \$([\d,]+\.\d+)", "NAV | $1,234.50",
                 lambda x: float(x.replace(",", ""))) == 1234.50
    assert _grab(r"Days Tracked:\*\* (\d+)", "**Days Tracked:** 488", int) == 488
    with pytest.raises(AssertionError, match="missing expected field"):
        _grab(r"Peak NAV \| \$([\d,]+\.\d+)", "no peak here")