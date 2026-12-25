"""Восстановление локальных результатов без оплачиваемых запросов."""

import json

import pytest

from harness.generate.runner.checkpoints import Checkpoints
from harness.generate.runner.mock import build_mock_runner


@pytest.fixture
def saved(tmp_path):
    runner = build_mock_runner("stub", release="prism-1.0-0626", verbose=False)
    runner.results_dir = tmp_path
    experiment = runner.run_experiment("A", release="prism-1.0-0626", task_ids=["A1"])
    files = Checkpoints(tmp_path, experiment.experiment_name)
    return runner, files, next(files.parts.glob("*.json"))


@pytest.mark.parametrize("damage", ["json", "task", "index", "response", "model"])
def test_resume_rejects_bad_part_before_generation(saved, damage):
    runner, files, path = saved
    original = files.summary.read_bytes()
    data = json.loads(path.read_bytes())
    if damage == "json":
        path.write_text('{"unfinished":')
    else:
        if damage == "task":
            data["task_id"] = "A2"
        if damage == "index":
            data["runs"][0]["run_index"] = 1
        if damage == "response":
            data["runs"][0]["response"] = "changed"
        if damage == "model":
            data["model_id"] = "another"
        path.write_text(json.dumps(data))
    damaged = path.read_bytes()
    runner.adapter_factory = lambda *_: pytest.fail("Повторный вызов модели")
    with pytest.raises(ValueError, match=path.name):
        runner.run_experiment("A", release="prism-1.0-0626", task_ids=["A1"], resume=files.name)
    assert files.summary.read_bytes() == original and path.read_bytes() == damaged


def test_rebuild_keeps_summary_on_bad_part(saved):
    runner, files, path = saved
    original = files.summary.read_bytes()
    path.write_text("{")
    with pytest.raises(ValueError, match="Повреждена"):
        runner.rebuild_from_parts(files.name)
    assert files.summary.read_bytes() == original


def test_unanswered_legacy_part_can_be_resumed(saved):
    runner, files, path = saved
    data = json.loads(path.read_bytes())
    data["runs"][0].update(success=True, response=" ", response_hash="")
    path.write_text(json.dumps(data))
    summary = json.loads(files.summary.read_bytes())
    summary["task_results"][0] = data
    files.summary.write_text(json.dumps(summary))
    assert not files.load_part("A1", "mock").runs[0].success
    assert files.load_part("A2", "mock") is None
    experiment = runner.run_experiment(
        "A", release="prism-1.0-0626", task_ids=["A1"], resume=files.name
    )
    assert experiment.task_results[0].runs[0].completed


def test_rebuild_rejects_external_directory(tmp_path):
    with pytest.raises(ValueError):
        Checkpoints(tmp_path, "../external")
    (tmp_path / "experiment.parts").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError):
        Checkpoints(tmp_path, "experiment")


@pytest.mark.parametrize("damage", ["empty", "model", "name", "answer", "foreign"])
def test_rebuild_refuses_loss_or_mixed_parts(saved, damage):
    runner, files, path = saved
    if damage == "name":
        data = json.loads(files.summary.read_bytes())
        data["experiment_name"] = "other"
        files.summary.write_text(json.dumps(data))
    elif damage == "empty":
        path.unlink()
    else:
        data = json.loads(path.read_bytes())
        if damage == "model":
            data["model_id"] = "different"
        elif damage == "foreign":
            data["task_id"] = "B1"
            path = files.parts / "B1__mock.json"
        else:
            data["runs"][0].update(response="other", response_hash="")
        path.write_text(json.dumps(data))
    original = files.summary.read_bytes()
    with pytest.raises(ValueError):
        runner.rebuild_from_parts(files.name)
    assert files.summary.read_bytes() == original


def test_rebuild_preserves_plan_and_updates_missing(tmp_path):
    release = "prism-1.1-1226"
    runner = build_mock_runner("stub", release=release, verbose=False)
    runner.results_dir = tmp_path
    exp = runner.run_experiment("B", task_ids=["P1-1-001", "P1-1-002"], release=release, runs=2)
    files = Checkpoints(tmp_path, exp.experiment_name)
    original = files.summary.read_bytes()
    path = files.parts / "P1-1-002__mock.json"
    backup = path.read_bytes()
    path.unlink()
    with pytest.raises(ValueError, match="потеряет"):
        runner.rebuild_from_parts(files.name)
    assert files.summary.read_bytes() == original
    # Сбой между записью .parts и первой сборкой сводки.
    exp.task_results = []
    exp.audit["missing"] = []
    files.save(exp)
    incomplete = runner.rebuild_from_parts(files.name)
    assert incomplete.tasks_count == 2 and incomplete.runs_per_task == 2
    assert [(r["task"], r["run_index"]) for r in incomplete.audit["missing"]] == [
        ("P1-1-002", 0),
        ("P1-1-002", 1),
    ]
    path.write_bytes(backup)
    restored = runner.rebuild_from_parts(files.name)
    assert not restored.audit["missing"]
    assert restored.total_tokens == exp.total_tokens


def test_same_second_experiments_have_separate_storage(tmp_path, monkeypatch):
    from datetime import datetime

    from harness.generate.runner import engine

    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 1, 1, tzinfo=tz)

    monkeypatch.setattr(engine, "datetime", FixedClock)
    runner = build_mock_runner("stub", release="prism-1.0-0626", verbose=False)
    runner.results_dir = tmp_path
    first = runner.run_experiment("A", release="prism-1.0-0626", task_ids=["A1"])
    files = Checkpoints(tmp_path, first.experiment_name)
    original = files.summary.read_bytes()
    second = runner.run_experiment("A", release="prism-1.0-0626", task_ids=["A2"])
    assert second.experiment_name > first.experiment_name
    assert files.summary.read_bytes() == original
    assert files.load_part("A2", "mock") is None
    assert Checkpoints(tmp_path, second.experiment_name).load_part("A1", "mock") is None


def test_resume_does_not_repurchase_missing_part(saved):
    runner, files, path = saved
    original = files.summary.read_bytes()
    path.unlink()
    runner.adapter_factory = lambda *_: pytest.fail("Повторная генерация")
    with pytest.raises(ValueError, match="сохранённые попытки"):
        runner.run_experiment("A", release="prism-1.0-0626", task_ids=["A1"], resume=files.name)
    assert files.summary.read_bytes() == original


@pytest.mark.parametrize(
    "options",
    [
        dict(model_keys=[]),
        dict(model_keys=["mock", "mock"]),
        dict(model_keys=["mock", "typo"]),
        dict(task_ids=["A1", "unknown"]),
        dict(runs=0),
    ],
)
def test_estimate_and_run_reject_same_invalid_plan(tmp_path, options):
    runner = build_mock_runner("stub", release="prism-1.0-0626", verbose=False)
    runner.results_dir = tmp_path
    runner.adapter_factory = lambda *_: pytest.fail("Запрос модели")
    for action in (runner.estimate, runner.run_experiment):
        with pytest.raises(ValueError):
            action("A", release="prism-1.0-0626", **options)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("operation", ["resume", "rebuild"])
@pytest.mark.parametrize("response", ["other", " "])
def test_saved_answer_cannot_be_replaced_or_lost(saved, operation, response):
    from harness.generate.hashing import compute_hash

    runner, files, path = saved
    original = files.summary.read_bytes()
    data = json.loads(path.read_bytes())
    data["runs"][0].update(response=response, response_hash=compute_hash(response))
    path.write_text(json.dumps(data))
    runner.adapter_factory = lambda *_: pytest.fail("Повторная генерация")
    with pytest.raises(ValueError, match="сохранённый ответ"):
        if operation == "resume":
            runner.run_experiment("A", release="prism-1.0-0626", task_ids=["A1"], resume=files.name)
        else:
            runner.rebuild_from_parts(files.name)
    assert files.summary.read_bytes() == original
