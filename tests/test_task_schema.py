"""Контракт пакета PRISM-1.1 проверяется до обращения к модели или 1С."""

import pytest
import yaml

from harness.bank.task_yaml import read_task_yaml


@pytest.fixture
def spec():
    return {
        "id": "P1-1-001",
        "name": "Пример",
        "authors": [{"name": "Автор"}],
        "difficulty": "hard",
        "tags": {"skill": ["строки"]},
        "prompt": "Пример условия",
        "interface": {"entry_point_patterns": ["Пример"]},
        "metadata": {"expected_objects": ["Справочник.Товары"]},
        "evaluation": {"optimization_applicable": True, "scored_profiles": ["rows"]},
    }


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("id", "garbage"),
        ("author", "Автор"),
        ("authors", []),
        ("authors", [{"name": "  "}]),
        ("difficulty", "expert"),
        ("prompt", "   "),
        ("interface.entry_point_patterns", []),
        ("interface.entry_point_patterns", ["("]),
        ("metadata.expected_objects", []),
        ("evaluation.score_profiles", ["rows"]),
        ("evaluation.optimization_applicable", "false"),
        ("evaluation.lock_order_check", "false"),
        ("evaluation.lock_order_check", True),
        ("evaluation.optimization_applicable", False),
    ],
)
def test_invalid_task_spec(spec, tmp_path, field, value):
    group, _, name = field.rpartition(".")
    block = spec[group] if group else spec
    block[name] = value
    path = tmp_path / "task.yaml"
    path.write_text(yaml.safe_dump(spec), encoding="utf-8")
    with pytest.raises(ValueError, match="task.yaml"):
        read_task_yaml(path)


@pytest.mark.parametrize("kind", ["old-format", "zero"])
def test_reject_legacy_and_reserved_task_number(spec, tmp_path, kind):
    prefix, number = spec["id"].rsplit("-", 1)
    if kind == "old-format":
        spec["id"] = f"{prefix.replace('-', '')}-{int(number):02d}"
    else:
        spec["id"] = f"{prefix}-{0:03d}"
    path = tmp_path / "task.yaml"
    path.write_text(yaml.safe_dump(spec), encoding="utf-8")
    with pytest.raises(ValueError, match="task.yaml"):
        read_task_yaml(path)


def test_duplicate_nested_key(tmp_path):
    path = tmp_path / "task.yaml"
    path.write_text("evaluation:\n  scored_profiles: [rows]\n  scored_profiles: []\n")
    with pytest.raises(ValueError, match="Повтор ключа"):
        read_task_yaml(path)


def test_multiple_authors_and_verbatim_prompt(spec, tmp_path):
    spec["authors"].append({"name": "Другой автор"})
    spec["prompt"] = "  Условие\n\nИнтерфейс\n"
    path = tmp_path / "task.yaml"
    path.write_text(yaml.safe_dump(spec, allow_unicode=True), encoding="utf-8")
    fields = read_task_yaml(path)
    assert fields["prompt"] == spec["prompt"]
    assert fields["authors"][1] == {"name": "Другой автор", "github": None}
    assert fields["scored_profiles"] == ["rows"]
    assert fields["entry_point_patterns"] == spec["interface"]["entry_point_patterns"]
    assert fields["expected_objects"] == spec["metadata"]["expected_objects"]


@pytest.mark.parametrize(
    "required", ["authors", "difficulty", "interface", "metadata", "evaluation"]
)
def test_missing_required_section(spec, required, tmp_path):
    del spec[required]
    path = tmp_path / "task.yaml"
    path.write_text(yaml.safe_dump(spec), encoding="utf-8")
    with pytest.raises(ValueError, match=required):
        read_task_yaml(path)


@pytest.mark.parametrize("number", ["000", "01", "1000", "٠١٢"])
def test_invalid_number_in_temporary_copy(spec, tmp_path, number):
    spec["id"] = f"P1-2-{number}"
    path = tmp_path / "task.yaml"
    path.write_text(yaml.safe_dump(spec), encoding="utf-8")
    with pytest.raises(ValueError, match="001 до 999"):
        read_task_yaml(path)


def test_legacy_copy_does_not_depend_on_directory(tmp_path):
    folder = tmp_path / "P1-1-001_temp"
    folder.mkdir()
    path = folder / "task.yaml"
    doc = dict(id="B1", name="Пример", difficulty="easy", prompt="  Текст\n")
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    assert read_task_yaml(path) == doc


@pytest.mark.parametrize("extra", ["interface", "metadata", "evaluation", "authors"])
def test_flat_task_cannot_silently_drop_structured_fields(tmp_path, extra):
    path = tmp_path / "task.yaml"
    doc = dict(id="B1", name="Пример", difficulty="easy", prompt="Текст")
    doc[extra] = {}
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    with pytest.raises(ValueError, match=extra):
        read_task_yaml(path)


def test_structured_id_cannot_fall_back_to_flat_schema(tmp_path):
    path = tmp_path / "task.yaml"
    path.write_text("id: P1-1-001\nname: test\ndifficulty: hard\nprompt: test\n")
    with pytest.raises(ValueError, match="interface"):
        read_task_yaml(path)
