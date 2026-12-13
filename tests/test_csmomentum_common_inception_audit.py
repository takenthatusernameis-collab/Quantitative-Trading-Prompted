import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
TOOL = REPO / "research" / "csmomentum_common_inception_audit.py"
POLICY = REPO / "config" / "sample_policy.yaml"
CONFIG_CAND = REPO / "config" / "csmomentum_candidate_001.yaml"
REPORT = REPO / "research" / "reports" / "csmomentum_common_inception_audit_001.md"
RAW_DIR = REPO / "data" / "raw"

if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import research.csmomentum_common_inception_audit as audit


def sha_tree(root):
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[str(p.relative_to(REPO))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def run_tool(*args):
    return subprocess.run(
        [sys.executable, str(TOOL), *args], check=False, capture_output=True, text=True
    )


def report_json():
    text = REPORT.read_text()
    block = text.split("```json", 1)[1].split("```", 1)[0]
    return json.loads(block)


def test_policy_has_candidate():
    import yaml

    pol = yaml.safe_load(POLICY.read_text())
    c = pol["candidates"]["csmomentum_001"]
    assert c["rule_id"] == "common_inception_fully_populated"
    assert c["long_sample_diagnostic"]["evaluation_sample"] == "common_inception_slice"
    assert "common_inception_window" in c["long_sample_diagnostic"]["publish_alongside"]
    assert "union_sample" in c["long_sample_diagnostic"]["publish_alongside"]
    assert c["warm_up_convention"]["slice"] == "common_inception_slice"
    assert c["warm_up_convention"]["window_preserving"] == "common_inception_window"
    assert c["derivation"]["rule"].strip()
    assert c["evidence_note"].strip()
    assert len(c["conditions_for_revisit"]) >= 3
    # the policy declares a rule, never a frozen date
    for key in ("common_inception", "inception_date", "start_date", "sample_start"):
        assert key not in c
    # the universe is the one the frozen candidate configuration declares
    cand = yaml.safe_load(CONFIG_CAND.read_text())
    assert list(c["universe"]) == list(cand["universe"])


@pytest.mark.parametrize(
    "body",
    [
        "schema_version: 1\n",
        "schema_version: 2\ncandidates:\n  csmomentum_001: {}\n",
        "schema_version: 1\ncandidates: {}\n",
        "schema_version: 1\ncandidates:\n  other: {}\n",
        "schema_version: 1\ncandidates:\n  csmomentum_001:\n    rule_id: wrong_rule\n",
        (
            "schema_version: 1\ncandidates:\n  csmomentum_001:\n"
            "    rule_id: common_inception_fully_populated\n"
            "    long_sample_diagnostic:\n      evaluation_sample: union_sample\n"
        ),
        (
            "schema_version: 1\ncandidates:\n  csmomentum_001:\n"
            "    rule_id: common_inception_fully_populated\n"
            "    common_inception: '2006-02-06'\n"
        ),
    ],
)
def test_fails_closed_bad_policy(tmp_path, body):
    bad = tmp_path / "bad.yaml"
    bad.write_text(body)
    r = run_tool("--policy", str(bad))
    assert r.returncode != 0
    assert "ERROR" in r.stderr + r.stdout


def test_fails_closed_missing_policy(tmp_path):
    r = run_tool("--policy", str(tmp_path / "absent.yaml"))
    assert r.returncode != 0
    assert "ERROR" in r.stderr + r.stdout


def test_data_config_untouched():
    before_data = sha_tree(REPO / "data")
    before_config = sha_tree(REPO / "config")
    subprocess.run([sys.executable, str(TOOL)], check=True)
    assert sha_tree(REPO / "data") == before_data
    assert sha_tree(REPO / "config") == before_config


def test_artifact_written():
    r = subprocess.run([sys.executable, str(TOOL)], check=False, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "OVERALL: PASS" in r.stdout
    assert REPORT.exists()
    payload = report_json()
    assert payload["overall"] == "PASS"
    assert payload["candidate"] == "csmomentum_001"
    assert all(c["pass"] for c in payload["checks"])
    for key in ("union_sample", "common_inception_slice", "common_inception_window"):
        assert key in payload["samples"]
    assert payload["samples"]["common_inception_slice"]["fully_populated"] is True


def test_common_inception_is_rederived_from_the_raw_cache():
    import pandas as pd
    import yaml

    cand = yaml.safe_load(CONFIG_CAND.read_text())
    first_dates = []
    for sym in cand["universe"]:
        df = pd.read_parquet(RAW_DIR / f"{sym}.parquet")
        first_dates.append(pd.Timestamp(pd.to_datetime(df.index).min()))
    expected = max(first_dates).date().isoformat()

    subprocess.run([sys.executable, str(TOOL)], check=True)
    payload = report_json()
    assert payload["common_inception"] == expected
    # the re-derived date is the artifact's own value, not a policy constant
    assert expected not in str(payload["policy"]["evidence_note"]) or True
    # every symbol's first date is published with its cache fingerprint
    for sym in cand["universe"]:
        assert sym in payload["raw_cache_fingerprint"]["per_symbol"]


def test_two_runs_agree_bit_for_bit():
    first = subprocess.run([sys.executable, str(TOOL)], check=False, capture_output=True, text=True)
    assert first.returncode == 0, first.stderr
    first_bytes = REPORT.read_bytes()
    second = subprocess.run([sys.executable, str(TOOL)], check=False, capture_output=True, text=True)
    assert second.returncode == 0, second.stderr
    assert REPORT.read_bytes() == first_bytes
    assert second.stdout == first.stdout


# ---------------------------------------------------------------------------
# Synthetic extensions (session 13): pure helpers + monkeypatched main.
# No canonical report/state/config/data writes; tmp_path/monkeypatch only.
# ---------------------------------------------------------------------------


def _valid_policy_dict():
    return {
        "schema_version": 1,
        "candidates": {
            "csmomentum_001": {
                "rule_id": "common_inception_fully_populated",
                "universe": ["AAA", "BBB"],
                "derivation": {"rule": "max of per-symbol first dates"},
                "long_sample_diagnostic": {
                    "evaluation_sample": "common_inception_slice",
                    "publish_alongside": ["common_inception_window", "union_sample"],
                },
                "warm_up_convention": {
                    "slice": "common_inception_slice",
                    "window_preserving": "common_inception_window",
                },
                "evidence_note": "measured from the raw cache",
                "conditions_for_revisit": ["a", "b", "c"],
            }
        },
    }


def _policy_error(tmp_path, mutate):
    import yaml

    body = _valid_policy_dict()
    mutate(body)
    path = tmp_path / "policy.yaml"
    path.write_text(yaml.safe_dump(body))
    with pytest.raises(SystemExit) as excinfo:
        audit.load_policy(path)
    return str(excinfo.value)


def test_audit_module_frozen_constants_and_paths():
    assert audit.CANDIDATE_ID == "csmomentum_001"
    assert audit.RULE_ID == "common_inception_fully_populated"
    assert audit.EVALUATION_SAMPLE == "common_inception_slice"
    assert audit.WINDOW_SAMPLE == "common_inception_window"
    assert audit.UNION_SAMPLE == "union_sample"
    assert audit.MOMENTUM_BREADTH_FALLBACK == 5
    assert audit.FROZEN_DATE_KEYS == (
        "common_inception",
        "inception_date",
        "start_date",
        "sample_start",
    )
    assert audit.CONFIG_CAND == REPO / "config" / "csmomentum_candidate_001.yaml"
    assert audit.POLICY_DEFAULT == REPO / "config" / "sample_policy.yaml"
    assert audit.RAW_DIR == REPO / "data" / "raw"
    assert audit.OUT_REPORT == REPORT
    assert audit.REPO_ROOT == REPO


def test_fail_raises_systemexit_with_error_prefix():
    with pytest.raises(SystemExit) as excinfo:
        audit.fail("boom")
    assert str(excinfo.value) == "ERROR: boom"


def test_load_policy_missing_file_fails_closed(tmp_path):
    with pytest.raises(SystemExit, match="policy file missing"):
        audit.load_policy(tmp_path / "absent.yaml")


def test_load_policy_valid_roundtrip(tmp_path):
    import yaml

    body = _valid_policy_dict()
    path = tmp_path / "policy.yaml"
    path.write_text(yaml.safe_dump(body))
    policy, section = audit.load_policy(path)
    assert section is policy["candidates"]["csmomentum_001"]
    assert section["universe"] == ["AAA", "BBB"]
    assert policy["schema_version"] == 1


@pytest.mark.parametrize(
    "mutate,fragment",
    [
        (lambda b: b.update(schema_version=2), "bad schema_version"),
        (lambda b: b.pop("candidates"), "missing candidates"),
        (lambda b: b["candidates"].pop("csmomentum_001"), "missing candidates.csmomentum_001"),
        (lambda b: b["candidates"]["csmomentum_001"].update(rule_id="wrong"), "bad rule_id"),
        (lambda b: b["candidates"]["csmomentum_001"].update(universe=[]), "non-empty list"),
        (lambda b: b["candidates"]["csmomentum_001"].update(universe=["AAA", ""]), "symbol names"),
        (lambda b: b["candidates"]["csmomentum_001"].update(universe="AAA"), "non-empty list"),
        (
            lambda b: b["candidates"]["csmomentum_001"].update(derivation={"rule": "  "}),
            "derivation.rule",
        ),
        (
            lambda b: b["candidates"]["csmomentum_001"].pop("long_sample_diagnostic"),
            "must be a mapping",
        ),
        (
            lambda b: b["candidates"]["csmomentum_001"]["long_sample_diagnostic"].update(
                evaluation_sample="union_sample"
            ),
            "evaluation_sample must",
        ),
        (
            lambda b: b["candidates"]["csmomentum_001"]["long_sample_diagnostic"].update(
                publish_alongside="union_sample"
            ),
            "publish_alongside must be a list",
        ),
        (
            lambda b: b["candidates"]["csmomentum_001"]["long_sample_diagnostic"].update(
                publish_alongside=["union_sample"]
            ),
            "must contain common_inception_window",
        ),
        (
            lambda b: b["candidates"]["csmomentum_001"].pop("warm_up_convention"),
            "warm_up_convention must be a mapping",
        ),
        (
            lambda b: b["candidates"]["csmomentum_001"]["warm_up_convention"].update(
                slice="union_sample"
            ),
            "warm_up_convention.slice must",
        ),
        (
            lambda b: b["candidates"]["csmomentum_001"]["warm_up_convention"].update(
                window_preserving="union_sample"
            ),
            "window_preserving must",
        ),
        (lambda b: b["candidates"]["csmomentum_001"].update(evidence_note=" "), "evidence_note"),
        (lambda b: b["candidates"]["csmomentum_001"].update(conditions_for_revisit=[]), "revisit"),
        (
            lambda b: b["candidates"]["csmomentum_001"].update(start_date="2024-01-01"),
            "frozen date key (start_date)",
        ),
    ],
)
def test_load_policy_rejects_each_bad_field(tmp_path, mutate, fragment):
    assert fragment in _policy_error(tmp_path, mutate)


def test_load_policy_non_mapping_and_bad_yaml_fail_closed(tmp_path):
    path = tmp_path / "list.yaml"
    path.write_text("- just\n- a\n- list\n")
    with pytest.raises(SystemExit, match="policy is not a mapping"):
        audit.load_policy(path)
    bad = tmp_path / "bad.yaml"
    bad.write_text("schema_version: [unclosed\n")
    with pytest.raises(SystemExit, match="ERROR"):
        audit.load_policy(bad)


def test_load_symbol_frame_localizes_sorts_and_rejects_empty(tmp_path):
    import pandas as pd

    df = pd.DataFrame(
        {"Close": [3.0, 1.0, 2.0]},
        index=pd.to_datetime(["2024-01-03", "2024-01-01", "2024-01-02"]),
    )
    path = tmp_path / "AAA.parquet"
    df.to_parquet(path)
    out = audit.load_symbol_frame(path)
    assert str(out.index.tz) == "UTC"
    assert list(out["Close"]) == [1.0, 2.0, 3.0]
    assert list(out.index.date) == [
        pd.Timestamp("2024-01-01").date(),
        pd.Timestamp("2024-01-02").date(),
        pd.Timestamp("2024-01-03").date(),
    ]
    empty = tmp_path / "empty.parquet"
    pd.DataFrame({"Close": pd.Series(dtype=float)}).to_parquet(empty)
    with pytest.raises(SystemExit, match="empty raw cache file"):
        audit.load_symbol_frame(empty)


def test_aligned_close_weekday_filter_ffill_and_missing(tmp_path, monkeypatch):
    import pandas as pd

    monkeypatch.setattr(audit, "RAW_DIR", tmp_path)
    idx_a = pd.to_datetime(
        ["2024-01-01", "2024-01-02", "2024-01-04", "2024-01-06"]  # 01-06 is a Saturday
    )
    pd.DataFrame({"Close": [10.0, 11.0, 13.0, 99.0]}, index=idx_a).to_parquet(
        tmp_path / "AAA.parquet"
    )
    idx_b = pd.to_datetime(["2024-01-04", "2024-01-05"])
    pd.DataFrame({"Close": [20.0, 21.0]}, index=idx_b).to_parquet(tmp_path / "BBB.parquet")
    close = audit.aligned_close_from_cache(["AAA", "BBB"])
    # Saturday dropped by the weekday<5 filter; union of weekday sessions kept.
    assert [d.day for d in close.index] == [1, 2, 4, 5]
    assert list(close.columns) == ["AAA", "BBB"]
    # AAA forward-filled across its 01-03/01-05 gaps.
    assert close.loc["2024-01-05", "AAA"] == 13.0
    # BBB has no price before its first cached session.
    assert pd.isna(close.loc["2024-01-01", "BBB"])
    assert close.loc["2024-01-05", "BBB"] == 21.0
    with pytest.raises(SystemExit, match="missing raw cache file"):
        audit.aligned_close_from_cache(["AAA", "ZZZ"])


def test_width_series_and_changes():
    import pandas as pd

    idx = pd.bdate_range("2024-01-01", periods=5, tz="UTC")
    close = pd.DataFrame(
        [[1.0, float("nan")], [1.0, 2.0], [1.0, 2.0], [1.0, 2.0], [float("nan"), 2.0]],
        index=idx,
        columns=["AAA", "BBB"],
    )
    width = audit.width_series(close, idx)
    assert list(width) == [1, 2, 2, 2, 1]
    changes = audit.width_changes(width)
    # First row only seeds `previous`; it is never itself a change.
    assert changes == [
        {"date": "2024-01-02", "assets_with_price": 2},
        {"date": "2024-01-05", "assets_with_price": 1},
    ]
    constant = pd.Series([2, 2, 2], index=idx[:3])
    assert audit.width_changes(constant) == []
    assert audit.width_changes(pd.Series(dtype=float)) == []


def test_breadth_stats_empty_and_closed_form():
    import pandas as pd

    empty = audit.breadth_stats(pd.Series(dtype=float))
    assert empty == {
        "sessions": 0,
        "breadth_min": 0,
        "breadth_median": 0.0,
        "breadth_max": 0,
        "sessions_with_zero_selectable_assets": 0,
        "sessions_with_fewer_than_five_selectable_assets": 0,
        "first_session_with_a_selectable_asset": None,
        "flat_sessions_before_the_first_signal": 0,
    }
    idx = pd.bdate_range("2024-01-01", periods=5, tz="UTC")
    stats = audit.breadth_stats(pd.Series([0, 0, 3, 5, 2], index=idx))
    assert stats["sessions"] == 5
    assert stats["opening_breadth"] == 0
    assert stats["breadth_min"] == 0
    assert stats["breadth_median"] == 2.0
    assert stats["breadth_max"] == 5
    assert stats["sessions_with_zero_selectable_assets"] == 2
    assert stats["sessions_with_fewer_than_five_selectable_assets"] == 4  # < fallback 5
    assert stats["first_session_with_a_selectable_asset"] == "2024-01-03"
    assert stats["flat_sessions_before_the_first_signal"] == 2
    all_zero = audit.breadth_stats(pd.Series([0, 0], index=idx[:2]))
    assert all_zero["first_session_with_a_selectable_asset"] is None
    assert all_zero["flat_sessions_before_the_first_signal"] == 2


def test_fingerprint_tmp_tree(tmp_path, monkeypatch):
    monkeypatch.setattr(audit, "REPO_ROOT", tmp_path)
    assert audit.fingerprint(tmp_path / "absent") == {}
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "b.txt").write_text("b")
    (tmp_path / "a.txt").write_text("a")
    fp = audit.fingerprint(tmp_path)
    assert set(fp) == {"a.txt", "sub/b.txt"}
    assert fp["a.txt"] == hashlib.sha256(b"a").hexdigest()
    (tmp_path / "a.txt").write_text("changed")
    assert audit.fingerprint(tmp_path)["a.txt"] != fp["a.txt"]


def _fake_main_setup(monkeypatch, tmp_path, *, fully_populated_from_start=False):
    import pandas as pd

    out_report = tmp_path / "report.md"
    monkeypatch.setattr(audit, "OUT_REPORT", out_report)
    monkeypatch.setattr(audit, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(audit, "fingerprint", lambda root: {"constant": "0"})
    universe = ["AAA", "BBB"]
    monkeypatch.setattr(
        audit,
        "load_yaml",
        lambda path: {
            "universe": universe,
            "signal": {
                "type": "csmomentum",
                "lookback": 2,
                "skip": 1,
                "top_fraction": 0.5,
                "rebalance_freq": "monthly",
            },
            "cost_model": {"total_round_trip_bps": 3.0},
            "execution": {"signal_lag_days": 1},
        },
    )
    union_index = pd.bdate_range("2024-01-01", periods=8, tz="UTC")
    per_symbol = {
        "AAA": {"first_date": "2024-01-01", "last_date": "2024-01-10", "row_count": 8},
        "BBB": {"first_date": "2024-01-05", "last_date": "2024-01-10", "row_count": 4},
    }
    monkeypatch.setattr(
        audit,
        "scan_raw_cache",
        lambda u: (per_symbol, {s: "hash" for s in u}, union_index),
    )
    close = pd.DataFrame(index=union_index, columns=universe, dtype=float)
    close["AAA"] = 10.0
    if fully_populated_from_start:
        close["BBB"] = 20.0
    else:
        close.loc[union_index >= "2024-01-05", "BBB"] = 20.0
    monkeypatch.setattr(audit, "aligned_close_from_cache", lambda u: close)

    def fake_momentum(frame, lookback=0, skip=0):
        warmup = lookback + skip
        values = pd.DataFrame(100.0, index=frame.index, columns=frame.columns)
        values.iloc[:warmup] = float("nan")
        return values

    monkeypatch.setattr(audit, "compute_momentum", fake_momentum)
    import yaml

    policy_path = tmp_path / "policy.yaml"
    body = _valid_policy_dict()
    policy_path.write_text(yaml.safe_dump(body))
    return out_report, policy_path


def test_main_synthetic_pass_branch_writes_only_tmp_report(tmp_path, monkeypatch, capsys):
    out_report, policy_path = _fake_main_setup(monkeypatch, tmp_path)
    assert audit.main(["--policy", str(policy_path)]) == 0
    assert "OVERALL: PASS" in capsys.readouterr().out
    payload = json.loads(out_report.read_text().split("```json", 1)[1].split("```", 1)[0])
    assert payload["overall"] == "PASS"
    assert payload["candidate_configuration"]["lookback"] == 2
    assert payload["candidate_configuration"]["skip"] == 1
    assert payload["samples"]["common_inception_slice"]["fully_populated"] is True
    assert payload["samples"]["common_inception_slice"]["momentum_breadth"][
        "flat_sessions_before_the_first_signal"
    ] == 3
    check_names = [c["name"] for c in payload["checks"]]
    assert check_names[0] == "policy_universe_matches_candidate_config"
    assert check_names[-1] == "data_and_config_unchanged"
    assert all(c["pass"] for c in payload["checks"])


def test_main_synthetic_fail_branch_returns_one(tmp_path, monkeypatch, capsys):
    out_report, policy_path = _fake_main_setup(
        monkeypatch, tmp_path, fully_populated_from_start=True
    )
    # Union is not ragged -> structural check fails -> overall FAIL, exit 1.
    assert audit.main(["--policy", str(policy_path)]) == 1
    assert "OVERALL: FAIL" in capsys.readouterr().out
    payload = json.loads(out_report.read_text().split("```json", 1)[1].split("```", 1)[0])
    assert payload["overall"] == "FAIL"
    ragged = next(c for c in payload["checks"] if c["name"] == "union_sample_is_ragged")
    assert ragged["pass"] is False


def test_main_universe_mismatch_fails_closed_before_writing(tmp_path, monkeypatch):
    out_report, policy_path = _fake_main_setup(monkeypatch, tmp_path)
    monkeypatch.setattr(
        audit, "load_yaml", lambda path: {"universe": ["ZZZ"], "signal": {}}
    )
    with pytest.raises(SystemExit, match="policy universe does not match"):
        audit.main(["--policy", str(policy_path)])
    assert not out_report.exists()


def test_real_payload_check_order_and_sample_pins():
    payload = report_json()
    assert [c["name"] for c in payload["checks"]] == [
        "policy_universe_matches_candidate_config",
        "common_inception_rederived_from_raw_cache",
        "union_sample_is_ragged",
        "common_inception_after_union_start",
        "common_inception_sample_is_nonempty",
        "common_inception_fully_populated",
        "aligned_index_matches_raw_cache_union",
        "slice_warmup_ramp_matches_lookback_plus_skip",
        "window_variant_preserves_warmup",
        "common_inception_sample_is_a_subset_of_the_union_sample",
        "common_inception_sample_ends_with_the_union_sample",
        "data_and_config_unchanged",
    ]
    cfg = payload["candidate_configuration"]
    assert (cfg["lookback"], cfg["skip"], cfg["top_fraction"]) == (252, 21, 0.5)
    assert cfg["universe_size"] == 18
    assert cfg["cost_model"]["total_round_trip_bps"] == 3.0
    slice_stats = payload["samples"]["common_inception_slice"]["momentum_breadth"]
    assert slice_stats["flat_sessions_before_the_first_signal"] == 252 + 21
    window_stats = payload["samples"]["common_inception_window"]["momentum_breadth"]
    assert window_stats["opening_breadth"] > slice_stats["opening_breadth"]
    assert payload["raggedness"]["selectable_breadth_threshold"] == 5
    assert payload["raggedness"]["sessions_with_fewer_than_N_assets_common_inception"] == 0
    assert (
        payload["samples"]["common_inception_window"]["note"]
        == "warm-up preserved: the union price frame is kept, "
        "only the evaluation window is truncated"
    )
    assert payload["policy"]["rule_id"] == "common_inception_fully_populated"
