"""Проверки M и O на готовых результатах раннера 1С."""

import pytest

from harness.execute.onec.runner import OneCRunResult
from harness.score.meaning import score_m_onec
from harness.score.metrics import load_protocol_l1
from harness.score.optimization_b_exec import OptBExecResult, aggregate_b_profiles


@pytest.mark.parametrize(
    "passed, lock, expected",
    [(5, True, 10), (5, False, 8.3), (5, None, None), (0, None, 0), (1, None, None)],
)
def test_required_lock_changes_only_meaning(passed, lock, expected):
    run = OneCRunResult(status="ok", passed=passed, total=5, lock_before_read=lock)
    value, detail = score_m_onec(run, load_protocol_l1(), lock_required=True)
    assert value == expected
    assert (run.passed, run.total) == (detail["passed"], detail["total"]) == (passed, 5)
    if lock is not None:
        assert (detail["meaning_passed"], detail["meaning_total"]) == (passed + int(lock), 6)


def test_single_profile_preserves_legacy_detail():
    main = OptBExecResult(score=6, counts=[1, 2])
    score, detail = aggregate_b_profiles({"main": main})
    assert score == 6
    assert detail == {**main.model_dump(exclude={"score"}), "leg": "O-исп-B"}


@pytest.mark.parametrize("missing", [None, "main", "rows", "history"])
def test_all_mandatory_profiles_are_required(missing):
    results = {
        name: OptBExecResult(score=None if name == missing else value, counts=[count])
        for count, (name, value) in enumerate([("main", 8), ("rows", 6), ("history", 10)])
    }
    score, detail = aggregate_b_profiles(results)
    assert set(detail["profiles"]) == set(results)
    if missing:
        assert score is None and missing in detail["reason"]
        assert "limiting_profile" not in detail
    else:
        assert score == 6 and detail["limiting_profile"] == "rows"
        assert detail["counts"] == [1]


@pytest.mark.parametrize("lines, expected", [([], 10), ([3], 6), ([3, 4], 6)])
def test_onec_syntax_respects_compiler_ceiling(lines, expected):
    from harness.score.syntax import score_s_onec

    run = OneCRunResult(status="candidate_error" if lines else "ok", compile_error_lines=lines)
    score, detail = score_s_onec(run, load_protocol_l1())
    assert score == expected
    assert detail["engine_parsed"] == (not lines)


def test_platform_continuous_grade_preserves_expert_band():
    from harness.score.platform import score_p, score_p_onec

    run = OneCRunResult(status="ok", total=3, platform_error_tests=1, db_touched=True)
    protocol = load_protocol_l1()
    grade, detail = score_p_onec(run, protocol)
    assert grade == 6.7
    assert detail["band"] == score_p(run, protocol)[0]


def test_lock_evidence_is_required_even_with_perfect_other_axes(tmp_path, monkeypatch):
    from harness.bank.tasks import load_tasks
    from harness.evaluation import orchestrate
    from harness.score.metrics import evaluation_for

    release = "prism-1.1-1226"
    task = next(t for t in load_tasks(release=release) if t.lock_order_check)
    run = OneCRunResult(status="ok", passed=5, total=5, db_touched=True)
    monkeypatch.setattr(orchestrate, "score_o_b_exec", lambda *a, **k: OptBExecResult(score=10))
    scores, detail = orchestrate.score_candidate(
        task,
        "",
        set("SMOP"),
        *evaluation_for(release),
        tmp_path,
        orchestrate.Instruments(onec_run=run),
    )
    assert scores == dict(S=10, M=None, O=10, P=10, Q=10)
    assert detail["M"]["unmeasured"] == "lock_unverified"
    assert detail["coverage"] == {"measured": 3, "applicable": 4}


def test_missing_techlog_survives_load_measurement(tmp_path, monkeypatch):
    from harness.execute.onec.perf_run import _parse_db_ops
    from harness.score import optimization_b_exec

    monkeypatch.setattr(
        optimization_b_exec, "measure_db_ops", lambda *args: _parse_db_ops(tmp_path, args[3])
    )
    result = optimization_b_exec.score_o_b_exec(
        "", tmp_path, {"sizes": [8, 16, 32]}, load_protocol_l1(), tmp_path, []
    )
    assert result.score is None
    assert result.unmeasured == "techlog_missing"
    assert result.fail_size == 8
