"""Проверки реальных пакетов PRISM-1.1 при сборке банка."""

import pytest
import yaml

from harness.bank.tasks import load_tasks


def test_runtime_and_package_agree():
    tasks = load_tasks(release="prism-1.1-1226")
    assert tasks
    for task in tasks:
        raw = yaml.safe_load((task.dir / "task.yaml").read_text(encoding="utf-8"))
        assert task.prompt == raw["prompt"]
        assert task.difficulty == raw["difficulty"]
        assert task.authors
        assert task.scored_profiles == raw["evaluation"].get("scored_profiles", [])
        assert task.optimization_applicable == raw["evaluation"]["optimization_applicable"]
        assert task.candidate_object_document == raw["interface"].get("candidate_object_document")
        assert task.lock_order_check == raw["evaluation"].get("lock_order_check", False)


def test_package_directory_must_match_id(tmp_path, monkeypatch):
    from harness.bank import releases

    task = load_tasks(release="prism-1.1-1226")[0]
    spec = yaml.safe_load((task.dir / "task.yaml").read_text(encoding="utf-8"))
    folder = tmp_path / "wrong_directory"
    folder.mkdir()
    path = folder / "task.yaml"
    path.write_text(yaml.safe_dump(spec), encoding="utf-8")
    monkeypatch.setattr(releases, "package_paths", lambda *_: [path])
    with pytest.raises(ValueError, match="каталог не соответствует ID"):
        load_tasks(release="prism-1.1-1226", split="open")
