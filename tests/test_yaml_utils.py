"""Общий загрузчик YAML для конфигурации и задач."""

import pytest
import yaml

from harness.utils.yaml import read_yaml


def test_read_yaml_preserves_prompt(tmp_path):
    path = tmp_path / "task.yaml"
    path.write_text("prompt: |\n  Первая строка\n  Вторая строка\n", encoding="utf-8")
    assert read_yaml(path) == {"prompt": "Первая строка\nВторая строка\n"}


def test_read_yaml_rejects_nested_duplicates(tmp_path):
    path = tmp_path / "models.yaml"
    path.write_text("models:\n  - id: first\n    id: second\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Повтор ключа YAML в блоке со строки 2"):
        read_yaml(path)


def test_read_yaml_rejects_python_tags(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("value: !!python/tuple [1, 2]", encoding="utf-8")
    with pytest.raises(yaml.constructor.ConstructorError):
        read_yaml(path)
