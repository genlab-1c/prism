"""Порядок событий TLOCK и SDBL для задания проведения документа."""

import pytest

from harness.execute.onec.runner import OneCRunResult
from harness.score.metrics import load_protocol_l1
from harness.score.platform import score_p


def test_lock_order_does_not_change_platform_score():
    protocol = load_protocol_l1()
    wrong = OneCRunResult(
        status="ok",
        passed=4,
        total=4,
        db_touched=True,
        lock_check_required=True,
        lock_before_read=False,
    )
    assert score_p(wrong, protocol)[0] == 10
    missing = wrong.model_copy(update={"lock_before_read": None})
    assert score_p(missing, protocol)[0] == 10
    normal = wrong.model_copy(update={"lock_check_required": False})
    assert score_p(normal, protocol)[0] == 10


def test_required_lock_is_scored_in_meaning(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from harness.evaluation import orchestrate

    protocol = load_protocol_l1()
    task = SimpleNamespace(testable=True, category="B", lock_order_check=True)
    monkeypatch.setattr(orchestrate.onec, "available", lambda: True)
    run = OneCRunResult(
        status="ok",
        passed=4,
        total=4,
        db_touched=True,
        lock_check_required=True,
        lock_before_read=False,
    )
    monkeypatch.setattr(orchestrate, "_onec_run_for", lambda *args: run)
    score, detail = orchestrate._score_meaning(task, "", protocol, tmp_path, SimpleNamespace())
    assert score == 8
    assert (detail["meaning_passed"], detail["meaning_total"]) == (4, 5)
    assert score_p(run, protocol)[0] == 10
    run.lock_before_read = True
    assert orchestrate._score_meaning(task, "", protocol, tmp_path, SimpleNamespace())[0] == 10
    run.lock_before_read = None
    assert orchestrate._score_meaning(task, "", protocol, tmp_path, SimpleNamespace())[0] is None
    run.passed = 2
    assert orchestrate._score_meaning(task, "", protocol, tmp_path, SimpleNamespace())[0] is None

    run.passed = 0
    score, detail = orchestrate._score_meaning(task, "", protocol, tmp_path, SimpleNamespace())
    assert score == detail["band"] == 0
    assert (detail["meaning_passed"], detail["meaning_total"]) == (0, 4)
    assert detail["lock_before_read"] is None

    for status in ("infra_error", "no_result"):
        run.status = status
        assert (
            orchestrate._score_meaning(task, "", protocol, tmp_path, SimpleNamespace())[0] is None
        )


@pytest.fixture
def posting(monkeypatch):
    from harness.bank.tasks import load_tasks
    from harness.evaluation import check

    task = next(t for t in load_tasks(release="prism-1.1-1226") if t.id == "P1-1-014")
    monkeypatch.setattr(check.onec, "available", lambda: True)
    return task


@pytest.mark.parametrize("observed, expected", [(False, "ok"), (True, "fail"), (None, "fail")])
def test_control_requires_evidence_of_early_read(posting, monkeypatch, observed, expected):
    from harness.evaluation import check

    run = OneCRunResult(
        status="ok", passed=5, total=5, lock_check_required=True, lock_before_read=observed
    )
    monkeypatch.setattr(check.onec, "run_candidate", lambda *args: run)
    items = check._check_controls([posting])["items"]
    status, text = next(item for item in items if "read_before_lock.bsl" in item[1])
    assert status == expected
    assert "блокировка до чтения" in text


@pytest.mark.parametrize(
    "tag, observed", [("cm", False), ("cm", None), ("bm", False), ("rows_m", None), ("none", True)]
)
def test_check_requires_correct_lock_for_all_references(
    posting, monkeypatch, tmp_path, tag, observed
):
    from types import SimpleNamespace

    from harness.evaluation import check
    from harness.score.optimization_b_exec import OptBExecResult

    def execute(code, directory, work, patterns):
        lock = observed if work.name == f"{posting.id}_{tag}" else True
        return OneCRunResult(
            status="ok", passed=5, total=5, lock_check_required=True, lock_before_read=lock
        )

    def measure(code, directory, spec, protocol, work, patterns):
        return OptBExecResult(score=10 if work.name.endswith("_oc") else 4)

    monkeypatch.setattr(check, "get_runner", lambda: SimpleNamespace(available=lambda: True))
    monkeypatch.setattr(check, "_canonical_diagnostics", lambda *args: None)
    monkeypatch.setattr(check.onec, "run_candidate", execute)
    monkeypatch.setattr(check, "score_o_b_exec", measure)
    items = check._run_canonicals([posting], load_protocol_l1(), tmp_path)["items"]
    status, text = items[0]
    assert status == ("ok" if tag == "none" else "fail")
    assert ("6/6" if tag == "none" else "нет данных" if observed is None else "5/6") in text
