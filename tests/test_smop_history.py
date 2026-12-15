"""Проверка сохранённых баллов PRISM-1.0 без повторного запуска решений."""

import json
from itertools import product

import pytest

from harness import PRISM
from harness.bank.tasks import load_tasks
from harness.evaluation.validation import check_scores, check_versions
from harness.score.metrics import evaluation_for
from harness.score.quality import coverage


def test_archived_scores_and_coverage():
    release = "prism-1.0-0626"
    constitution, protocol = evaluation_for(release)
    assert (constitution.version, protocol.version) == ("1.3.0", "1.4.0")
    tasks = {task.id: task for task in load_tasks(release=release)}
    archive = PRISM / "results/auto" / release
    seen = set()
    for category, stamp in (("A", "031633"), ("B", "031637")):
        path = archive / f"experiment_{category}_20260617_{stamp}_auto_l1.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        check_versions(data, constitution, protocol)
        for group in data["tasks"]:
            task = tasks[group["task_id"]]
            assert task.category == category
            # В архиве некоторые model_id менялись между задачами одной модели.
            key = task.id, group["model_name"]
            assert key not in seen
            seen.add(key)
            (run,) = group["runs"]
            check_scores(run, task, constitution)
            measured, applicable = coverage(
                run["scores"],
                category,
                constitution,
                optimization_applicable=task.optimization_applicable,
            )
            assert run["detail"]["coverage"] == {
                "measured": measured,
                "applicable": applicable,
            }, key
    models = {name for _, name in seen}
    assert len(models) == 65
    assert len(tasks) == 35
    assert seen == set(product(tasks, models))


def test_executor_selection_and_compatibility(monkeypatch, tmp_path):
    from harness.evaluation.orchestrate import score_candidate
    from harness.score import registry

    old, protocol = evaluation_for("prism-1.0-0626")
    current, _ = evaluation_for("prism-1.1-1226")
    assert protocol.scorer == "atomic"
    check_versions(
        dict(protocol_version=protocol.version, constitution_version=old.version), old, protocol
    )
    with pytest.raises(ValueError):
        check_versions(
            dict(
                protocol_version=protocol.version, constitution_version=old.version, scorer="other"
            ),
            old,
            protocol,
        )
    monkeypatch.setitem(registry._SCORERS, "test", lambda *_: ({"Q": 7}, {}))
    selected = protocol.model_copy(update={"scorer": "test"})
    assert score_candidate(None, "", set(), old, selected, tmp_path, None) == ({"Q": 7}, {})
    with pytest.raises(ValueError, match="Несовместимые"):
        score_candidate(None, "", set(), current, selected, tmp_path, None)


def test_aggregation_excludes_missing_q_and_keeps_zero():
    from harness.evaluation.protocol import stages
    from harness.stats.leaderboard import summarize_runs

    runs = [
        {"scores": {"Q": q, "M": q, "P": 10, "O": 6}, "detail": {}} for q in (10, 10, 8, 4, 0, None)
    ]
    result = summarize_runs(runs)
    assert result["scores"]["Q"] == 6.4
    assert (result["attempts"], result["measured"]["Q"], result["solved"]) == (6, 5, 2)
    assert stages(runs[0], min_o=6)["accepted"]
    assert not stages(runs[0], min_o=7)["accepted"]
    assert summarize_runs(runs) == result
