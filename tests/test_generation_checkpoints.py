"""Восстановление локальных результатов без оплачиваемых запросов."""

import json

import pytest

from harness.generate.runner.checkpoints import Checkpoints
from harness.generate.runner.mock import build_mock_runner


@pytest.fixture
def saved(tmp_path):
    runner = build_mock_runner("stub", verbose=False)
    runner.results_dir = tmp_path
    experiment = runner.run_experiment("A", task_ids=["A1"])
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
        runner.run_experiment("A", task_ids=["A1"], resume=files.name)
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
    assert not files.load_part("A1", "mock").runs[0].success
    assert files.load_part("A2", "mock") is None
    experiment = runner.run_experiment("A", task_ids=["A1"], resume=files.name)
    assert experiment.task_results[0].runs[0].completed


def test_rebuild_rejects_external_directory(tmp_path):
    with pytest.raises(ValueError):
        Checkpoints(tmp_path, "../external")
    (tmp_path / "experiment.parts").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError):
        Checkpoints(tmp_path, "experiment")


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
    runner = build_mock_runner("stub", verbose=False)
    runner.results_dir = tmp_path
    runner.adapter_factory = lambda *_: pytest.fail("Запрос модели")
    for action in (runner.estimate, runner.run_experiment):
        with pytest.raises(ValueError):
            action("A", **options)
    assert not list(tmp_path.iterdir())
