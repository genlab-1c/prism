"""Конституция SMOP, правила L1 и таксономия ошибок для выбранного выпуска."""

from __future__ import annotations

import re
from itertools import pairwise
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from harness import PRISM
from harness.bank import releases
from harness.schemas.profiles import COUNT_MODES, ROWS_COUNT_MODES
from harness.schemas.releases import Version
from harness.score.registry import resolve_scorer
from harness.utils.yaml import read_yaml


class AxisSpec(BaseModel):
    """Блок одной оси в конституции профиля SMOP."""

    model_config = ConfigDict(extra="allow")

    name: str
    name_en: str
    applies_to: list[str]
    applicability: Literal["category", "task"] = "task"


class Constitution(BaseModel):
    """конституция профиля SMOP — определения осей, шкала, правило Q."""

    profile: str = "atomic"
    valid_scores: list[int]
    axes: dict[str, AxisSpec]
    q_formula: Literal["mean_of_applicable"]
    q_primary_result: str  # vector
    thresholds: dict[str, int]  # high / acceptable / low
    version: str

    def applicable_axes(self, category: str, *, optimization_applicable: bool = True) -> list[str]:
        """Оси категории с учётом применимости оптимизации к конкретной задаче."""
        return [
            axis
            for axis, spec in self.axes.items()
            if category in spec.applies_to
            and (axis != "O" or spec.applicability == "category" or optimization_applicable)
        ]


def metric_path(
    root: Path, kind: Literal["l1", "constitution"], version: str, *, profile: str = "atomic"
) -> Path:
    """Один документ на адрес SMOP / профиль / вид / версия."""
    if not isinstance(profile, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", profile):
        raise ValueError(f"Недопустимый профиль SMOP: {profile!r}")
    if (
        kind not in ("l1", "constitution")
        or not isinstance(version, str)
        or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version)
    ):
        raise ValueError(f"Недопустимая версия {kind}: {version!r}")
    metrics = root / "metrics"
    candidates = [metrics / "smop" / profile / kind / f"{version}.yaml"]
    if profile == "atomic":
        candidates.append(metrics / kind / f"{version}.yaml")
    matches = []
    for path in candidates:
        if not path.exists() and not path.is_symlink():
            continue
        if not path.is_file() or path.resolve() != root.resolve() / path.relative_to(root):
            raise ValueError(f"Недопустимая ссылка на версию {kind} {version}")
        matches.append(path)
    if not matches:
        raise ValueError(
            f"Нет файла {kind} для версии {version} профиля {profile}: {candidates[0].relative_to(root)}"
        )
    if len(matches) > 1:
        raise ValueError(f"Две редакции {kind} с одной версией {version}: {matches}")
    return matches[0]


def _metric(root, kind, version, profile):
    if version is None:
        selected = releases.defaults(root).default_release
        settings = releases.manifest(root, selected)["evaluation"]
        default_profile = settings.get("smop_profile", "atomic")
        if profile is not None and profile != default_profile:
            raise ValueError(f"Укажите версию {kind} для профиля {profile}")
        profile = default_profile
        version = settings["protocol_version" if kind == "l1" else "constitution_version"]
    elif profile is None:
        profile = "atomic"
    path = metric_path(root, kind, version, profile=profile)
    doc = read_yaml(path)
    meta = doc.get("meta") if isinstance(doc, dict) else None
    actual = meta.get("version") if isinstance(meta, dict) else None
    if actual != version:
        raise ValueError(f"требуется {version}, в {path.relative_to(root)} указана версия {actual}")
    return doc, profile, path


def load_constitution(
    root: Path = PRISM, *, version: str | None = None, profile: str | None = None
) -> Constitution:
    doc, profile, _ = _metric(root, "constitution", version, profile)
    return Constitution(
        profile=profile,
        valid_scores=doc["scale"]["valid_scores"],
        axes=doc["smop"],
        q_formula=doc["quality_score"]["formula"],
        q_primary_result=doc["quality_score"]["primary_result"],
        thresholds=doc["quality_thresholds"],
        version=doc["meta"]["version"],
    )


# ── метрика: протокол L1 ─────────────────────────────────────────────────────


class ScoringRule(BaseModel):
    """Строка таблицы scoring.table: порог → балл (см. шапку протоколе L1)."""

    model_config = ConfigDict(
        populate_by_name=True, extra="forbid", strict=True, allow_inf_nan=False
    )

    score: int
    bound: float | None = None  # граница сравнения (нет у хвостовой строки)
    exclusive: bool = False  # строгое сравнение (< / >)
    is_else: bool = Field(False, alias="else")  # хвост «во всех прочих случаях»


class Scoring(BaseModel):
    """Таблица балла оси: сигнал → балл (единственный источник порогов для оси)."""

    model_config = ConfigDict(extra="allow")  # unit/floor_note/recall_rule — справочные

    direction: Literal["lower_is_better", "higher_is_better"]
    table: list[ScoringRule]
    anchor_max: int | None = None  # предел балла для медленного якоря
    cpu_limit_s: int | None = Field(default=None, gt=0, strict=True)

    @model_validator(mode="after")
    def validate_table(self):
        if not self.table or not self.table[-1].is_else:
            raise ValueError("Последняя строка таблицы должна содержать else: true")
        if self.table[-1].bound is not None or self.table[-1].exclusive:
            raise ValueError("Для else нельзя задавать границу")
        if any(a.score < b.score for a, b in pairwise(self.table)):
            raise ValueError("Балл не может расти при ухудшении результата")
        previous = None
        for rule in self.table[:-1]:
            if rule.is_else or rule.bound is None:
                raise ValueError("До else нужны строки с порогами bound")
            if previous is not None:
                ordered = (
                    rule.bound > previous
                    if self.direction == "lower_is_better"
                    else rule.bound < previous
                )
                if not ordered:
                    raise ValueError("Пороги должны идти по порядку от лучшего к худшему")
            previous = rule.bound
        return self

    def score_for(self, signal: float) -> int:
        """Балл по сигналу: строки сверху вниз, первый подходящий порог."""
        higher = self.direction == "higher_is_better"
        for rule in self.table[:-1]:
            if higher:
                hit = signal > rule.bound if rule.exclusive else signal >= rule.bound
            else:
                hit = signal < rule.bound if rule.exclusive else signal <= rule.bound
            if hit:
                return rule.score
        return self.table[-1].score


class CorrectnessGate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    m_below: float = Field(strict=True, ge=0, le=10)
    why: str | None = None


class L1Axis(BaseModel):
    """Блок оси в протоколе L1: таблица балла + параметры инструмента."""

    model_config = ConfigDict(extra="allow")  # instrument/signal/measures — справочные

    scoring: Scoring
    exec_scoring: Scoring | None = (
        None  # O: исполнительная нога (категория A): отклонение роста от оптимума → балл
    )
    b_exec_scoring: Scoring | None = (
        None  # O: исполнительная нога (категория B): рост обращений к данным с ростом базы
    )
    b_rows_scoring: Scoring | None = (
        None  # O: та же нога, но счётчик СТРОК — своя, более мягкая шкала (см. протокол)
    )
    pre_check: dict | None = None  # сразу 0 в обход таблицы баллов (оси S, P)
    compile_check: dict | None = None  # S кат. A: вердикт «собирается» от движка исполнения
    execution_only: bool = Field(default=False, strict=True)
    min_sizes: int = Field(default=2, ge=2, strict=True)
    correctness_gate: CorrectnessGate | None = None  # O: ниже какого M оптимальность не меряем
    cpu_limit_s: int | None = Field(default=None, gt=0, strict=True)
    cluster_gap: int = Field(
        default=3, ge=0, strict=True
    )  # S: соседние ParseError ≤N строк = одна причина
    compile_blocker_codes: list[str] | None = (
        None  # S: не-ParseError диагностики «не скомпилируется»
    )
    white_list: dict[str, float] | None = None  # O: код диагностики BSL LS → вес
    applies_to: list[str] | None = None  # только у P


class Acceptance(BaseModel):
    model_config = ConfigDict(extra="forbid")
    min_o: int = Field(strict=True, ge=0, le=10)


class ProtocolL1(BaseModel):
    """протокол L1 — как машина выводит балл."""

    profile: str = "atomic"
    scorer: str
    compatible_constitutions: list[Version] = Field(default_factory=list)
    axes: dict[str, L1Axis]
    acceptance: Acceptance
    version: str

    def scoring(self, axis: str) -> Scoring:
        return self.axes[axis].scoring

    def reachable(self, axis: str) -> list[int]:
        """Достижимые баллы = score из таблицы (+ 0, если у оси есть pre_check)."""
        a = self.axes[axis]
        scores = {r.score for r in a.scoring.table}
        if a.pre_check:
            scores.add(0)
        return sorted(scores)

    def o_weights(self) -> dict[str, float]:
        wl = self.axes["O"].white_list
        assert wl, "у оси O в протоколе L1 должен быть white_list"
        return wl

    def o_exec_scoring(self) -> Scoring:
        s = self.axes["O"].exec_scoring
        assert s, "у оси O в протоколе L1 нет блока exec_scoring (исполнительная нога)"
        return s

    def o_b_exec_scoring(self) -> Scoring:
        s = self.axes["O"].b_exec_scoring
        assert s, "у оси O в протоколе L1 нет блока b_exec_scoring (исполнительная нога кат. B)"
        return s

    def o_b_scoring_for(self, count_mode: str) -> Scoring:
        """Таблица балла кат. B под выбранный счётчик: рост строк судится своей шкалой.

        Рост обращений («запрос в цикле») и рост объёма («подними строки и сложи в коде») —
        пороки разной цены, мерить одной линейкой нечестно. См. b_rows_scoring в протоколе.
        """
        if count_mode not in COUNT_MODES:
            raise ValueError(f"Неизвестный счётчик perf.count: {count_mode!r}")
        if count_mode in ROWS_COUNT_MODES:
            s = self.axes["O"].b_rows_scoring
            assert s, "у оси O в протоколе L1 нет блока b_rows_scoring (счётчик строк кат. B)"
            return s
        return self.o_b_exec_scoring()


def load_protocol_l1(
    root: Path = PRISM, *, version: str | None = None, profile: str | None = None
) -> ProtocolL1:
    doc, profile, path = _metric(root, "l1", version, profile)
    descriptor = doc.get("protocol")
    if (
        not isinstance(descriptor, dict)
        or type(descriptor.get("level")) is not int
        or descriptor["level"] != 1
        or descriptor.get("name") != "auto"
    ):
        raise ValueError(f"{path}: ожидается автоматический протокол L1")
    meta = doc["meta"]
    resolve_scorer(meta.get("scorer"))
    compatible = meta.get("compatible_constitutions")
    if not compatible:
        raise ValueError(f"Не указаны совместимые конституции для {profile}")
    return ProtocolL1(
        profile=profile,
        scorer=meta["scorer"],
        compatible_constitutions=compatible,
        axes=doc["axes"],
        acceptance=doc.get("acceptance"),
        version=doc["meta"]["version"],
    )


def load_error_taxonomy(root: Path = PRISM) -> dict:
    """metrics/error_taxonomy.yaml — словарь «текст ошибки → код» для воронки отказа."""
    return read_yaml(root / "metrics" / "error_taxonomy.yaml")


def evaluation_for(release: str, root: Path = PRISM) -> tuple[Constitution, ProtocolL1]:
    """Конкретные правила выбранного банка, независимо от выпуска по умолчанию."""
    data = releases.manifest(root, release)
    evaluation = data["evaluation"]
    profile = evaluation.get("smop_profile", "atomic")
    try:
        version = evaluation.get("protocol_version")
        if not version:
            raise ValueError("версия не указана")
        protocol = load_protocol_l1(root, version=version, profile=profile)
    except ValueError as exc:
        raise ValueError(f"{release}: evaluation.protocol_version — {exc}") from exc
    try:
        version = evaluation.get("constitution_version")
        if not version:
            raise ValueError("версия не указана")
        constitution = load_constitution(root, version=version, profile=profile)
    except ValueError as exc:
        raise ValueError(f"{release}: evaluation.constitution_version — {exc}") from exc
    if constitution.version not in protocol.compatible_constitutions:
        raise ValueError(
            f"{release}: {profile} L1 {protocol.version} несовместим с конституцией {constitution.version}"
        )
    if set(protocol.axes) != set(constitution.axes) or set(protocol.axes) != set("SMOP"):
        raise ValueError(f"{release}: оси протокола и конституции не совпадают")
    allowed = set(constitution.valid_scores)
    for name, axis in protocol.axes.items():
        if axis.applies_to is not None and set(axis.applies_to) != set(
            constitution.axes[name].applies_to
        ):
            raise ValueError(f"{release}: {name}.applies_to противоречит конституции")
        tables = {"scoring": set(protocol.reachable(name))}
        if name == "S" and axis.compile_check and "ceiling" in axis.compile_check:
            ceiling = axis.compile_check["ceiling"]
            if type(ceiling) is not int or ceiling not in allowed:
                raise ValueError(f"{release}: S.compile_check.ceiling вне шкалы SMOP")
        for key in ("exec_scoring", "b_exec_scoring", "b_rows_scoring"):
            scale = getattr(axis, key)
            if scale is not None:
                tables[key] = {row.score for row in scale.table}
        for key, scores in tables.items():
            invalid = scores - allowed
            if invalid:
                raise ValueError(
                    f"{release}: {name}.{key} содержит баллы вне шкалы SMOP {sorted(invalid)}"
                )
    return constitution, protocol
