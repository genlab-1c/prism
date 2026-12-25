"""Сборка пакета без 1С и без зависимости от состава выпуска."""

from collections import Counter

import pytest
import yaml

from harness.bank import releases, tasks
from harness.bank.tasks import Task, load_tasks

PROFILE = "p_opt: 0\nsizes: [4, 8, 16]\ngrow: {}\ncall: '{{ENTRY}}()'\n"


@pytest.fixture
def package(tmp_path, monkeypatch):
    folder = tmp_path / "P1-1-001_example"
    folder.mkdir()
    path = folder / "task.yaml"
    doc = {
        "id": "P1-1-001",
        "name": "Пример",
        "authors": [{"name": "Автор"}],
        "difficulty": "medium",
        "tags": {"skill": ["строки"]},
        "prompt": "  Условие\n",
        "interface": {"entry_point_patterns": ["Пример"]},
        "metadata": {"expected_objects": ["Справочник.Товары"]},
        "evaluation": {"optimization_applicable": True, "scored_profiles": ["rows"]},
    }
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    (folder / "perf.yaml").write_text(PROFILE)
    profiles = folder / "profiles"
    profiles.mkdir()
    (profiles / "rows.yaml").write_text(PROFILE + "count: rows\n")
    (profiles / "rows_baseline.bsl").write_text("baseline")
    (profiles / "diagnostic.yaml").write_text("invalid: [")
    manifest = {
        "id": "example",
        "category": "B",
        "evaluation": {"environments": {"B": "1c-enterprise"}},
        "generation": {},
    }
    monkeypatch.setattr(releases, "manifest", lambda *_: manifest)
    monkeypatch.setattr(releases, "package_paths", lambda *_: [path])
    return folder


def _load():
    return load_tasks(release="example")[0]


def test_profile_snapshot_and_reload(package, monkeypatch):
    reads = Counter()
    read = tasks.read_yaml

    def counted(path):
        reads[path.name] += 1
        return read(path)

    monkeypatch.setattr(tasks, "read_yaml", counted)
    task = _load()
    assert task.prompt == "  Условие\n"
    assert task.authors[0].name == "Автор"
    assert task.expected_objects == ["Справочник.Товары"]
    assert task.entry_point_patterns == ["Пример"]
    assert task.requires_platform_profile
    assert reads == {"perf.yaml": 1, "rows.yaml": 1}
    for _ in range(3):
        task.validate_main_profile()
        assert task.additional_profiles()["rows"][0].count == "rows"
    assert reads == {"perf.yaml": 1, "rows.yaml": 1}
    path = package / "profiles/rows.yaml"
    path.write_text(PROFILE + "count: reg_rows\n")
    assert task.additional_profiles()["rows"][0].count == "reg_rows"
    assert reads["rows.yaml"] == 2
    path.unlink()
    with pytest.raises(ValueError, match="rows.yaml"):
        task.additional_profiles()


def test_legacy_profile_remains_optional_after_serialization():
    legacy = load_tasks(release="prism-1.0-0626", category="B")
    assert legacy
    for task in legacy:
        restored = Task.model_validate_json(task.model_dump_json())
        assert restored.optimization_applicable
        assert not restored.requires_platform_profile
        restored.validate_main_profile()


@pytest.mark.parametrize("enabled", [True, False])
def test_explicit_profile_policy_survives_serialization(package, enabled):
    path = package / "task.yaml"
    data = yaml.safe_load(path.read_text())
    data["evaluation"] = {"optimization_applicable": enabled}
    path.write_text(yaml.safe_dump(data))
    if not enabled:
        with pytest.raises(ValueError, match="отключённой оси"):
            _load()
        (package / "perf.yaml").unlink()
    restored = Task.model_validate_json(_load().model_dump_json())
    assert restored.optimization_applicable is enabled
    assert restored.requires_platform_profile is enabled


@pytest.mark.parametrize("name", ["perf.yaml", "profiles/rows.yaml", "profiles/rows_baseline.bsl"])
def test_missing_required_profile_file(package, name):
    (package / name).unlink()
    with pytest.raises(ValueError, match=name):
        _load()


@pytest.mark.parametrize("name", ["perf.yaml", "profiles/rows.yaml"])
def test_platform_profiles_need_three_sizes(package, name):
    (package / name).write_text(PROFILE.replace("[4, 8, 16]", "[4, 8]"))
    with pytest.raises(ValueError, match="sizes"):
        _load()
