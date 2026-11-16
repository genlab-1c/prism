"""Словарь тегов банка и проверка применимости тегов к задачам."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel

from harness import PRISM
from harness.utils.yaml import read_yaml


class TagDimension(BaseModel):
    """Измерение тегов: значения + мультизначность + применимость к категории."""

    multi: bool = True
    values: list[str]
    applies_to: list[str] | None = None  # None = ко всем категориям


class TagsVocab(BaseModel):
    """tasks/tags.yaml — закрытый словарь тегов по измерениям."""

    dimensions: dict[str, TagDimension]
    version: str

    def validate_task_tags(self, tags: dict[str, list[str]], category: str) -> list[str]:
        """Ошибки тегов задачи против словаря (пусто = валидно)."""
        errors = []
        for dim, values in (tags or {}).items():
            spec = self.dimensions.get(dim)
            if spec is None:
                errors.append(f"неизвестное измерение тегов {dim!r}")
                continue
            if spec.applies_to and category not in spec.applies_to:
                errors.append(f"измерение {dim!r} неприменимо к категории {category}")
            if not spec.multi and len(values) > 1:
                errors.append(f"измерение {dim!r} одно­значно, а задано {values}")
            seen = set()
            for v in values:
                if v in seen:
                    errors.append(f"{dim}: повтор тега {v!r}")
                    continue
                seen.add(v)
                if v not in spec.values:
                    errors.append(f"{dim}: неизвестный тег {v!r}")
        return errors


def load_tags_vocab(root: Path = PRISM) -> TagsVocab:
    doc = read_yaml(root / "tasks" / "tags.yaml")
    return TagsVocab(dimensions=doc["dimensions"], version=doc["meta"]["version"])
