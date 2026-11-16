"""Загрузка исторических и современных task.yaml в единое представление раннера."""

from pathlib import Path

import yaml
from pydantic import ValidationError

from harness.schemas.tasks import LegacyTaskSpec, PlatformTaskSpec
from harness.utils.yaml import read_yaml, validation_issues


def _runtime_fields(spec: PlatformTaskSpec) -> dict:
    data = spec.model_dump()
    data.update(data.pop("interface"))
    data.update(data.pop("metadata"))
    for key in ("scored_profiles", "lock_order_check"):
        data[key] = data["evaluation"].pop(key)
    return data


def read_task_yaml(path: Path) -> dict:
    """Читает исходный пакет и копии, которые раннер создаёт для нагрузочных тестов."""
    try:
        doc = read_yaml(path)
        if not isinstance(doc, dict):
            raise ValueError("Ожидается YAML-словарь")
        # По ADR-0002 ID сохраняется при переиспользовании и копировании пакета.
        task_id = doc.get("id")
        if isinstance(task_id, str) and task_id.startswith("P1-"):
            return _runtime_fields(PlatformTaskSpec.model_validate(doc))
        return LegacyTaskSpec.model_validate(doc).model_dump(exclude_unset=True)
    except ValidationError as exc:
        raise ValueError(f"{path}: {validation_issues(exc)}") from exc
    except (ValueError, yaml.YAMLError) as exc:
        raise ValueError(f"{path}: {exc}") from exc
