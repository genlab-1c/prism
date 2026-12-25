"""Доступ к архиву и прежним локальным экспериментам."""

import pytest

from harness.bank import holdout
from harness.evaluation import results
from harness.experiments import registry
from harness.generate.runner.mock import build_mock_runner

RELEASE = "prism-1.1-1226"


def test_archive_and_old_paths(tmp_path, monkeypatch):
    from harness.experiments import paths

    monkeypatch.setattr(holdout, "storage", lambda *_: tmp_path)
    root = tmp_path / "results"
    legacy = "prism-1.0-0626"
    name = "experiment_A_20260617_031633"
    archive = root / "archive" / legacy
    archive.mkdir(parents=True)
    path = archive / f"{name}.json"
    path.write_text('{"category":"A","task_results":[{"model_id":"x","runs":[{}]}]}')
    flat = root / path.name
    assert paths.archived_input(root, flat, legacy) == path
    assert paths.archived_input(root, tmp_path / path.name, legacy) == tmp_path / path.name
    assert registry.find(registry.short(name)) == path
    assert results.latest_experiment(root, "A", legacy, legacy) == path
    assert results.latest_experiment(root, "A", RELEASE, legacy) is None
    assert paths.generation_path(root, legacy, name) == path
    assert paths.find_directory(root, name) == archive
    assert results.auto_path(root / "auto", legacy, name).parent == root / "auto" / legacy
    assert registry.journals(path, legacy)[1].parent == root / "auto" / legacy
    runner = build_mock_runner("stub", release=legacy, verbose=False)
    with pytest.raises(ValueError, match="архив"):
        runner.rebuild_from_parts(name)
    flat.write_text("{}")
    with pytest.raises(ValueError, match="Неоднозначный"):
        paths.generation_path(root, legacy, name)
    with pytest.raises(ValueError, match="Неоднозначный"):
        registry.find(name)
