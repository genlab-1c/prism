"""Сборка задач из манифеста и файлов пакетов обоих выпусков."""

from __future__ import annotations

import re
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr

from harness import PRISM
from harness.bank import holdout, integrity, releases
from harness.bank.task_yaml import read_task_yaml
from harness.schemas.profiles import TaskPerf, TaskTests
from harness.schemas.releases import MetadataSearch
from harness.schemas.tasks import TaskAuthor, TaskId
from harness.utils import diagnostics as diag
from harness.utils.yaml import read_yaml


def main_profile_paths(folder: Path) -> tuple[Path, Path]:
    """Одна пара файлов на пакет. При миграции запрещаем смешивать две схемы."""
    legacy = folder / "perf.yaml", folder / "perf_baseline.bsl"
    current = folder / "profiles/main.yaml", folder / "profiles/main_baseline.bsl"
    if any(p.exists() for p in current):
        if any(p.exists() for p in legacy):
            raise ValueError(f"{folder.name}: конфликт perf.yaml и profiles/main.yaml")
        return current
    return legacy


def _load_profile(path: Path) -> TaskPerf:
    try:
        return TaskPerf.model_validate(read_yaml(path))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise ValueError(f"{path}: {exc}") from exc


class TaskEvaluation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    optimization_applicable: bool


class Task(BaseModel):
    """Пакет задачи из манифеста выпуска.

    Категория A: task.yaml (entry_point, signature) + tests.yaml + canonical.bsl —
    исполняется в OneScript. Категория B: task.yaml (entry_point_patterns,
    expected_objects) + config_spec.yaml + fixtures.yaml + tests.bsl + canonical.bsl —
    исполняется против синтетической базы 1С (harness/execute/onec).
    """

    id: TaskId
    name: str
    authors: list[TaskAuthor] = Field(default_factory=list)
    category: str  # "A" | "B"
    difficulty: str  # авторская оценка для разработчика 1С
    prompt: str
    dir: Path
    entry_point: str | None = None  # A: имя функции эталона
    signature: str | None = None  # A: точная сигнатура
    entry_point_patterns: list[str] = Field(default_factory=list)  # B: детекция функции
    candidate_object_document: str | None = None  # B: код в модуле объекта документа
    metadata_search: MetadataSearch = Field(
        default_factory=lambda: MetadataSearch(rounds=8, structures=5, unique_structures=False)
    )
    evaluation: TaskEvaluation | None = None  # В PRISM-1.0 секции evaluation не было.
    lock_order_check: bool = False  # B: TLOCK до чтения остатков для задач проведения
    expected_objects: list[str] = Field(
        default_factory=list
    )  # B: каталог и проверка доступности метаданных
    tests: TaskTests | None = None  # A: скрытые кейсы (tests.yaml)
    scored_profiles: list[str] = Field(default_factory=list)
    perf: TaskPerf | None = None  # Основной профиль O (perf.yaml)
    canonical: Path | None = None  # эталон, если есть
    perf_baseline: Path | None = None  # Медленный якорь оси O
    m_testing: str | None = None  # пометка вроде pending_harness
    tags: dict[str, list[str]] = Field(default_factory=dict)  # измерение → теги (срезы анализа)

    @property
    def optimization_applicable(self) -> bool:
        return self.evaluation is None or self.evaluation.optimization_applicable

    @property
    def requires_platform_profile(self) -> bool:
        """В старых пакетах применимость O явно не объявляли, профиль был необязателен."""
        return self.category == "B" and self.evaluation is not None and self.optimization_applicable

    def validate_main_profile(self) -> None:
        """Для старых платформенных задач допустим профиль с двумя размерами."""
        if not self.optimization_applicable and (self.perf or self.scored_profiles):
            raise ValueError("профиль O при отключённой оси")
        if self.requires_platform_profile and self.perf is None:
            raise ValueError(f"нет файла {main_profile_paths(self.dir)[0].relative_to(self.dir)}")
        if self.category == "B" and self.perf is not None:
            try:
                self.perf.validate_platform(
                    document=self.candidate_object_document,
                    min_sizes=3 if self.requires_platform_profile else 2,
                )
            except ValueError as exc:
                raise ValueError(
                    f"{main_profile_paths(self.dir)[0].relative_to(self.dir)}: {exc}"
                ) from exc

    # Профили принадлежат конкретной сборке задачи. Копии в другом каталоге
    # и изменённые файлы должны проходить повторную проверку.
    _profiles: dict[Path, tuple[tuple[int, int, int], TaskPerf]] = PrivateAttr(default_factory=dict)

    def _read_additional_profile(self, path: Path) -> TaskPerf:
        try:
            stat = path.stat()
        except OSError as exc:
            raise ValueError(f"{path}: {exc}") from exc
        stamp = stat.st_ino, stat.st_mtime_ns, stat.st_size
        cached = self._profiles.get(path)
        if cached is None or cached[0] != stamp:
            self._profiles[path] = stamp, _load_profile(path)
        return self._profiles[path][1]

    def additional_profiles(self) -> dict[str, tuple[TaskPerf, Path]]:
        """В оценку O входят только профили из scored_profiles."""
        names = self.scored_profiles
        if names and (self.category != "B" or self.perf is None):
            raise ValueError(f"{self.id}: scored_profiles requires category B and perf.yaml")
        if len(set(names)) != len(names):
            raise ValueError(f"{self.id}: duplicate profile")
        result = {}
        for name in names:
            if not re.fullmatch(r"[a-z][a-z0-9_-]*", name) or name == "main":
                raise ValueError(f"{self.id}: invalid profile {name!r}")
            folder = self.dir / "profiles"
            spec = self._read_additional_profile(folder / f"{name}.yaml")
            baseline = folder / f"{name}_baseline.bsl"
            if not baseline.is_file():
                raise ValueError(f"{self.id}: нет profiles/{baseline.name}")
            try:
                spec.validate_platform(document=self.candidate_object_document, min_sizes=3)
            except ValueError as exc:
                raise ValueError(f"{self.id}: profiles/{name}.yaml: {exc}") from exc
            result[name] = (spec, baseline)
        return result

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
    root: Path = PRISM,
    category: str | None = None,
    release: str | None = None,
    *,
    split: str | None = None,
) -> list[Task]:
    """По умолчанию доступны только открытые пакеты."""
    split = holdout.current() if split is None else split
    if split not in holdout.SPLITS:
        raise ValueError("Неизвестный раздел")
    tasks = []
    private = set()
    if not release and split != "open":
        raise ValueError("Закрытому разделу нужен --release")
    data = releases.manifest(root, release or releases.defaults(root).default_release)
    paths = releases.package_paths(root, data)
    integrity.verify_open(root, data, paths)
    context = releases.context_profile(root, data["generation"])
    search = context.limits.model_dump(exclude={"temperature", "max_tokens"}) if context else None
    if split != "open":
        extra = holdout.private_paths(root, data)
        private = set(extra)
        paths.extend(extra)
    seen = set()
    for task_yaml in paths:
        doc = read_task_yaml(task_yaml)
        folder = task_yaml.parent.name
        if (doc["id"].startswith("P1-") or folder.startswith("P1-")) and not folder.startswith(
            doc["id"] + "_"
        ):
            raise ValueError(f"{task_yaml}: каталог не соответствует ID задачи {doc['id']}")
        if doc["id"] in seen:
            raise ValueError(f"Повтор идентификатора задачи: {doc['id']}")
        seen.add(doc["id"])
        if split == "holdout" and task_yaml not in private:
            continue
        if "category" in data:
            if doc.setdefault("category", data["category"]) != data["category"]:
                raise ValueError(f"{doc['id']}: категория расходится с манифестом")
        if doc.get("category") not in data["evaluation"]["environments"]:
            raise ValueError(f"{doc['id']}: для категории задачи не задано окружение")
        if category and doc["category"] != category:
            continue
        task_dir = task_yaml.parent
        tests_path = task_dir / "tests.yaml"
        perf_path, baseline_path = main_profile_paths(task_dir)
        canonical_path = task_dir / "canonical.bsl"
        tasks.append(
            Task(
                **doc,
                dir=task_dir,
                **({"metadata_search": search} if search is not None else {}),
                tests=read_yaml(tests_path) if tests_path.exists() else None,
                perf=_load_profile(perf_path) if perf_path.exists() else None,
                canonical=canonical_path if canonical_path.exists() else None,
                perf_baseline=baseline_path if baseline_path.exists() else None,
            )
        )
    for task in tasks:
        try:
            task.validate_main_profile()
        except ValueError as exc:
            raise ValueError(f"{task.id}: {exc}") from exc
        task.additional_profiles()
    diag.log.debug("bank_loaded", extra={"release": data["id"], "count": len(tasks)})
    return tasks
