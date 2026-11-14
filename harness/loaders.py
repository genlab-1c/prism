"""
Загрузчики данных бенчмарка: YAML-контракты → Pydantic-модели.

Скореры берут банды из metrics/smop_l1_auto.yaml, раннер — оси из конституции
и издания, задачи — из пакетов, указанных в манифесте выпуска. Здесь нет ни одного порога.

Pydantic валидирует структуру YAML при загрузке: битый контракт падает сразу
с понятной ошибкой, а не глубоко в скорере.
"""

from __future__ import annotations

import re
from pathlib import Path

from pydantic import BaseModel, Field, field_validator

from harness import PRISM as PRISM
from harness.bank import releases
from harness.schemas.generation import Edition, Generation
from harness.schemas.generation import ModelAccess as ModelAccess
from harness.schemas.generation import ModelEntry as ModelEntry
from harness.schemas.profiles import COUNT_MODES as COUNT_MODES
from harness.schemas.profiles import ROWS_COUNT_MODES as ROWS_COUNT_MODES
from harness.schemas.profiles import TaskPerf, TaskTests
from harness.schemas.releases import MetadataSearch
from harness.score.metrics import Acceptance as Acceptance
from harness.score.metrics import AxisSpec as AxisSpec
from harness.score.metrics import Constitution as Constitution
from harness.score.metrics import L1Axis as L1Axis
from harness.score.metrics import ProtocolL1 as ProtocolL1
from harness.score.metrics import Scoring as Scoring
from harness.score.metrics import ScoringRule as ScoringRule
from harness.score.metrics import load_constitution as load_constitution
from harness.score.metrics import load_error_taxonomy as load_error_taxonomy
from harness.score.metrics import load_protocol_l1 as load_protocol_l1
from harness.score.metrics import metric_path as metric_path
from harness.utils.yaml import read_yaml

# ── задачи ───────────────────────────────────────────────────────────────────


class Task(BaseModel):
    """Пакет задачи из манифеста выпуска.

    Категория A: task.yaml (entry_point, signature) + tests.yaml + canonical.bsl —
    исполняется в OneScript. Категория B: task.yaml (entry_point_patterns,
    expected_objects) + config_spec.yaml + fixtures.yaml + tests.bsl + canonical.bsl —
    исполняется против синтетической базы 1С (harness/execute/onec).
    """

    id: str
    name: str
    category: str  # "A" | "B"
    difficulty: str
    prompt: str
    dir: Path
    entry_point: str | None = None  # A: имя функции эталона
    signature: str | None = None  # A: точная сигнатура
    entry_point_patterns: list[str] = Field(default_factory=list)  # B: детекция функции
    metadata_search: MetadataSearch = Field(
        default_factory=lambda: MetadataSearch(rounds=8, structures=5, unique_structures=False)
    )
    expected_objects: list[str] = Field(default_factory=list)  # B: сид оси P
    tests: TaskTests | None = None  # A: скрытые кейсы (tests.yaml)
    perf: TaskPerf | None = None  # A: данные исполнительной оценки O (perf.yaml)
    canonical: Path | None = None  # эталон, если есть
    perf_baseline: Path | None = None  # A: медленный якорь оси O (perf_baseline.bsl), если есть
    m_testing: str | None = None  # пометка вроде pending_harness
    tags: dict[str, list[str]] = Field(default_factory=dict)  # измерение → теги (срезы анализа)

    @field_validator("id")
    @classmethod
    def validate_task_number(cls, value: str) -> str:
        if value.startswith("P1-") and not re.fullmatch(r"P1-[0-9]+-(?!000)[0-9]{3}", value):
            raise ValueError("Номер задачи PRISM-1 должен состоять из трёх цифр от 001 до 999")
        return value

    @property
    def testable(self) -> bool:
        """Есть ли у задачи скрытые тесты (ось M исполнима).

        A — кейсы tests.yaml; B — полный комплект исполнения (спека базы,
        фикстуры, проверки tests.bsl).
        """
        if self.category == "B":
            return all(
                (self.dir / f).exists() for f in ("config_spec.yaml", "fixtures.yaml", "tests.bsl")
            )
        return self.tests is not None and bool(self.tests.tests)


def load_tasks(
    root: Path = PRISM, category: str | None = None, release: str | None = None
) -> list[Task]:
    """Загрузить пакеты в порядке, заданном манифестом выпуска."""
    tasks = []
    data = releases.manifest(root, release or releases.defaults(root).default_release)
    paths = releases.package_paths(root, data)
    search = data["generation"].get("metadata_search")
    seen = set()
    for task_yaml in paths:
        doc = read_yaml(task_yaml)
        if doc["id"] in seen:
            raise ValueError(f"Повтор идентификатора задачи: {doc['id']}")
        seen.add(doc["id"])
        if "category" in data:
            if doc.setdefault("category", data["category"]) != data["category"]:
                raise ValueError(f"{doc['id']}: категория расходится с манифестом")
        if doc.get("category") not in data["evaluation"]["environments"]:
            raise ValueError(f"{doc['id']}: для категории задачи не задано окружение")
        if category and doc["category"] != category:
            continue
        task_dir = task_yaml.parent
        tests_path = task_dir / "tests.yaml"
        perf_path = task_dir / "perf.yaml"
        canonical_path = task_dir / "canonical.bsl"
        baseline_path = task_dir / "perf_baseline.bsl"
        tasks.append(
            Task(
                **doc,
                dir=task_dir,
                **({"metadata_search": search} if search is not None else {}),
                tests=read_yaml(tests_path) if tests_path.exists() else None,
                perf=read_yaml(perf_path) if perf_path.exists() else None,
                canonical=canonical_path if canonical_path.exists() else None,
                perf_baseline=baseline_path if baseline_path.exists() else None,
            )
        )
    return tasks


# ── словарь тегов (контролируемый, для срезов анализа) ───────────────────────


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
            for v in values:
                if v not in spec.values:
                    errors.append(f"{dim}: неизвестный тег {v!r}")
        return errors


def load_tags_vocab(root: Path = PRISM) -> TagsVocab:
    doc = read_yaml(root / "tasks" / "tags.yaml")
    return TagsVocab(dimensions=doc["dimensions"], version=doc["meta"]["version"])


# ── издание и генерация ──────────────────────────────────────────────────────


def load_edition(name: str, root: Path = PRISM) -> Edition:
    return Edition(**read_yaml(root / "editions" / f"{name}.yaml"))


def load_generation(root: Path = PRISM) -> Generation:
    return Generation(
        models=read_yaml(root / "generation" / "models.yaml")["models"],
        params=read_yaml(root / "generation" / "params.yaml")["defaults"],
        prompts=read_yaml(root / "generation" / "prompts.yaml")["system"],
    )
