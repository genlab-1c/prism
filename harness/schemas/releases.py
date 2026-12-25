"""Структура YAML семейства, публичного выпуска и закрытого списка пакетов."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Identifier = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$")]
FamilyID = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]*$")]
Version = Annotated[str, Field(pattern=r"^\d+\.\d+\.\d+$")]
Day = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]
Category = Literal["A", "B"]


class Contract(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, str_min_length=1, str_strip_whitespace=True
    )


class ReleaseDefaults(Contract):
    default_release: Identifier
    legacy_release: Identifier


class Family(Contract):
    id: FamilyID
    title: str
    subtitle: str
    description: str
    paradigm: Identifier
    task_type: Identifier
    generation_mode: Identifier


class MetadataSearch(Contract):
    rounds: int = Field(gt=0)
    structures: int = Field(gt=0)
    unique_structures: bool


class ProfileRef(Contract):
    profile: FamilyID
    version: Version


class Versioned(Contract):
    id: FamilyID
    version: Version


class GenerationParams(Versioned):
    max_tokens: int = Field(gt=0)
    temperature: float = Field(ge=0, le=2)
    runs: int = Field(gt=0)
    retries: int = Field(ge=0)
    overrides: dict[str, dict] = {}


class SearchLimits(MetadataSearch):
    max_tokens: int = Field(gt=0)
    # Core использует 0; отдельные исследовательские каналы могут требовать 1.
    # Аудит сравнивает фактический запрос с выбранным профилем выпуска.
    temperature: float = Field(ge=0, le=2)


class ContextProfile(Versioned):
    strategy: Versioned
    prompt: ProfileRef
    limits: SearchLimits

    @model_validator(mode="after")
    def check_strategy(self):
        if self.strategy.id == "metadata-discovery-batch" and not self.limits.unique_structures:
            raise ValueError("Пакетный поиск требует учёта уникальных структур")
        return self


class Generation(Contract):
    prompts: ProfileRef
    params: ProfileRef
    context: ProfileRef | None = None


class Evaluation(Contract):
    environment_profile: Identifier
    methodology: Literal["SMOP"]
    smop_profile: FamilyID = "atomic"
    protocol_version: Version
    constitution_version: Version
    hidden_tests: bool
    environments: dict[Category, Literal["onescript", "1c-enterprise"]] = Field(min_length=1)
    audit: bool


class Holdout(Contract):
    test_cases: int | None = Field(default=None, ge=0)
    count: int = Field(ge=0)
    target: int = Field(gt=0)


Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Integrity(Contract):
    revision: int = Field(ge=1)
    frozen_at: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")
    algorithm: Literal["sha256"]
    open_digest: Digest
    holdout_digest: Digest

    @model_validator(mode="after")
    def check_time(self):
        datetime.strptime(self.frozen_at, "%Y-%m-%dT%H:%M:%SZ")
        return self


class PackageList(Contract):
    """В закрытом хранилище достаточно ID выпуска и списка путей."""

    id: Identifier
    tasks: list[str]

    @model_validator(mode="after")
    def unique_paths(self):
        if len(set(self.tasks)) != len(self.tasks):
            raise ValueError("Повтор пути пакета в манифесте")
        return self


class Release(PackageList):
    family: FamilyID
    version: str = Field(pattern=r"^\d+\.\d+$")
    title: str
    subtitle: str
    description: str
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    status: Literal["draft", "collecting", "open", "fixed"]
    opened_at: Day | None
    closed_at: Day | None
    category: Category | None = None
    generation: Generation
    evaluation: Evaluation
    open_target: int | None = Field(default=None, ge=0)
    holdout: Holdout | None = None
    integrity: Integrity | None = None

    @model_validator(mode="after")
    def check_release(self):
        opened = date.fromisoformat(self.opened_at) if self.opened_at else None
        closed = date.fromisoformat(self.closed_at) if self.closed_at else None
        if bool(opened) != (self.status in ("open", "fixed")) or bool(closed) != (
            self.status == "fixed"
        ):
            raise ValueError("Даты opened_at и closed_at не соответствуют статусу выпуска")
        if closed and opened and closed < opened:
            raise ValueError("Дата закрытия предшествует открытию выпуска")
        envs = self.evaluation.environments
        if any(env != {"A": "onescript", "B": "1c-enterprise"}[cat] for cat, env in envs.items()):
            raise ValueError("Окружение не соответствует категории задачи")
        if self.category and set(envs) != {self.category}:
            raise ValueError("Категория выпуска расходится с evaluation.environments")
        if ("B" in envs) != bool(self.generation.context):
            raise ValueError("generation.context требуется только для выпусков с категорией B")
        if self.open_target is not None and len(self.tasks) > self.open_target:
            raise ValueError("Число открытых пакетов превышает open_target")
        if self.status == "collecting" and (not self.holdout or self.category != "B"):
            raise ValueError("Для collecting требуется платформенный банк с holdout")
        if self.holdout:
            if self.open_target is None or not self.evaluation.audit:
                raise ValueError("Для holdout нужны open_target и evaluation.audit")
            if self.holdout.count > self.holdout.target:
                raise ValueError("holdout.count превышает holdout.target")
        if self.integrity is not None:
            if not self.holdout:
                raise ValueError("Паспорт целостности требует обеих частей выпуска")
            if self.holdout.count != self.holdout.target or len(self.tasks) != self.open_target:
                raise ValueError("Нельзя фиксировать неполный выпуск")
        return self
