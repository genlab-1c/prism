"""Проверка R4 на временном хранилище, без сети и закрытых пакетов."""

import pytest

from harness.bank import holdout
from harness.evaluation import results, store
from harness.experiments import registry
from harness.experiments.revisions import digest
from harness.generate.runner.mock import build_mock_runner

RELEASE = "prism-1.1-1226"


def test_new_run_and_legacy_discovery(tmp_path, monkeypatch):
    monkeypatch.setattr(holdout, "storage", lambda *_: tmp_path)
    root = tmp_path / "results"
    runner = build_mock_runner("stub", release=RELEASE, verbose=False)
    args = dict(category="B", release=RELEASE, task_ids=["P1-1-001"], runs=2)
    exp = runner.run_experiment(**args)
    name = exp.experiment_name
    folder = root / "runs" / RELEASE / name
    path = folder / f"{name}.json"
    assert registry.find(registry.short(name)) == path
    assert registry.inspect_run(path)["generation"]["completed"] == 2
    assert registry.read(folder / "manifest.json")["audit"]["planned_runs"] == {"mock": 2}
    assert results.latest_experiment(root, "B", RELEASE, "legacy") == path
    assert runner.run_experiment(**args, resume=name).task_results == exp.task_results
    path.unlink()
    assert runner.rebuild_from_parts(name).task_results == exp.task_results
    assert registry.read(path)["release"] == RELEASE
    old = root / "experiment_A_legacy.json"
    old.write_text("{}")
    assert set(registry.summaries()) == {old, path}
    data = dict(
        release=RELEASE,
        experiment_id=name,
        tasks=[
            dict(
                task_id="P1-1-001", model_id="mock/echo", runs=[dict(run_index=0, scores={"Q": 2})]
            )
        ],
    )
    score, _ = store.save_result(data)
    assert score.parent == folder / "scores"
    revision = score.parent / digest(data) / "evaluation.json"
    assert registry.read(revision) == data
    data["tasks"][0]["runs"][0]["scores"]["Q"] = 3
    store.save_result(data)
    assert registry.read(revision)["tasks"][0]["runs"][0]["scores"]["Q"] == 2
    assert results.latest_auto(root / "auto", "B", RELEASE, "legacy") == score
    assert registry.inspect_run(path)["evaluation"]["completed"] == 1
    with pytest.raises(ValueError, match="неизменяемую"):
        store.save_result(data, revision)
