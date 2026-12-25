"""Контракты плоского и структурированного task.yaml семейства PRISM-1."""

from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


def _validate_task_id(value: str) -> str:
    if not value.strip() or value != value.strip():
        raise ValueError("ID задачи не может быть пустым или содержать пробелы по краям")
    if value.startswith("P1-") and not re.fullmatch(r"P1-[0-9]+-(?!000)[0-9]{3}", value):
        raise ValueError("Номер задачи PRISM-1 должен состоять из трёх цифр от 001 до 999")
    return value


TaskId = Annotated[str, AfterValidator(_validate_task_id)]


class _Contract(BaseModel):
    # Нельзя обрезать пробелы и переводы строк во всём документе: prompt идёт модели.
    model_config = ConfigDict(extra="forbid", strict=True)


class LegacyTaskSpec(_Contract):
    """Плоское описание A/B. Категорию может задавать манифест выпуска."""

    id: TaskId
    name: str
    category: Literal["A", "B"] | None = None
    difficulty: str
    prompt: str
    tags: dict[str, list[str]] = Field(default_factory=dict)
    entry_point: str | None = None
    signature: str | None = None
    entry_point_patterns: list[str] = Field(default_factory=list)
    expected_objects: list[str] = Field(default_factory=list)
    m_testing: str | None = None


class TaskAuthor(_Contract):
    name: Label
    github: Label | None = Field(default=None, pattern=r"^https://github\.com/[A-Za-z0-9-]+/?$")


class TaskInterface(_Contract):
    entry_point_patterns: list[Label] = Field(min_length=1)
    candidate_object_document: Label | None = Field(default=None, pattern=r"^[^\W\d]\w*$")

    @field_validator("entry_point_patterns")
    @classmethod
    def valid_patterns(cls, patterns: list[str]) -> list[str]:
        for pattern in patterns:
            try:
                re.compile(pattern, re.IGNORECASE)
            except re.error as exc:
                raise ValueError(f"Некорректное регулярное выражение: {exc}") from exc
        return patterns


class TaskMetadata(_Contract):
    expected_objects: list[Label] = Field(min_length=1)


class Evaluation(_Contract):
    optimization_applicable: bool
    scored_profiles: list[Label] = Field(default_factory=list)
    lock_order_check: bool = False


class PlatformTaskSpec(_Contract):
    id: TaskId = Field(pattern=r"^P1-")
    name: Label
    authors: list[TaskAuthor] = Field(min_length=1)
    difficulty: Literal["easy", "medium", "hard"]
    tags: dict[Label, list[Label]] = Field(min_length=1)
    prompt: str = Field(pattern=r"\S")
    interface: TaskInterface
    metadata: TaskMetadata
    evaluation: Evaluation

    @model_validator(mode="after")
    def check_settings(self):
        if self.evaluation.lock_order_check and not self.interface.candidate_object_document:
            raise ValueError("lock_order_check требует interface.candidate_object_document")
        if not self.evaluation.optimization_applicable and self.evaluation.scored_profiles:
            raise ValueError("Нельзя включить scored_profiles при отключённой оси O")
        return self
