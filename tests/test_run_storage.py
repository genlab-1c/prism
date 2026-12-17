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


@pytest.mark.parametrize("damage", ["journal", "route", "manifest", "extra", "hash"])
def test_resume_and_rebuild_keep_the_original_record(tmp_path, monkeypatch, damage):
    from harness.utils.json_io import write_json_atomic

    monkeypatch.setattr(holdout, "storage", lambda *_: tmp_path)
    runner = build_mock_runner("stub", release=RELEASE, verbose=False)
    args = dict(category="B", release=RELEASE, task_ids=["P1-1-001"], runs=2)
    exp = runner.run_experiment(**args)
    name = exp.experiment_name
    path = registry.find(name)
    runner.run_experiment(**args, resume=name)
    assert registry.read(path) == exp.model_dump()
    part = next(path.with_suffix(".parts").glob("*.json"))
    pair = registry.read(part)
    if damage == "journal":
        pair["runs"][0]["api_requests"] = [{"provider": "changed"}]
    elif damage == "route":
        pair["route"] = {"provider": "other"}
        path.unlink()
    elif damage == "manifest":
        record = registry.read(path)
        record["audit"]["route"] = {"provider": "other"}
        write_json_atomic(path, record)
    elif damage == "extra":
        pair["runs"].append(dict(pair["runs"][0], run_index=2))
    else:
        pair["runs"][0]["response_hash"] = ""
    write_json_atomic(part, pair)
    before = path.read_bytes() if path.exists() else None
    runner.adapter_factory = lambda *_: pytest.fail("Повторная генерация")
    with pytest.raises(ValueError):
        runner.run_experiment(**args, resume=name)
    with pytest.raises(ValueError):
        runner.rebuild_from_parts(name)
    assert (path.read_bytes() if path.exists() else None) == before


def test_scored_trial_digest_survives_resume(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from harness.evaluation import orchestrate
    from harness.execute import runner
    from harness.experiments import lifecycle
    from harness.utils.json_io import write_json_atomic

    monkeypatch.setattr(holdout, "storage", lambda *_: tmp_path)
    monkeypatch.setattr(
        runner, "get_runner", lambda: SimpleNamespace(available=lambda: True, name="docker")
    )
    monkeypatch.setattr(orchestrate.onec, "verify_platform", lambda _: {"image_id": "test"})
    monkeypatch.setattr(orchestrate, "score_candidate", lambda *_: (dict.fromkeys("SMOPQ", 10), {}))
    generator = build_mock_runner("stub", release=RELEASE, verbose=False)
    plan = dict(
        release=RELEASE,
        category="B",
        models=["mock"],
        tasks=["P1-1-001"],
        edition="core",
        concurrency=1,
        score_concurrency=1,
        runs=2,
        runner="docker",
        score="parallel",
    )
    first = lifecycle.execute(plan, generator, lambda _: None)
    path = registry.find(first["id"])
    score = registry.auto_path(registry.root() / "auto", RELEASE, path.stem)
    saved = registry.read(score)
    trials = registry.read(path)["task_results"][0]["runs"]
    assert [r["trial_sha256"] for r in saved["tasks"][0]["runs"]] == [digest(r) for r in trials]
    assert registry.read(score.parent / digest(saved) / "evaluation.json") == saved
    monkeypatch.setattr(orchestrate, "run", lambda *_a, **_kw: pytest.fail("Повтор оценки"))
    assert lifecycle.execute(plan, generator, lambda _: None, resume=path.stem) == first
    saved["tasks"][0]["runs"][0]["trial_sha256"] = "changed"
    write_json_atomic(score, saved)
    with pytest.raises(ValueError, match="другому испытанию"):
        registry.inspect_run(path)
