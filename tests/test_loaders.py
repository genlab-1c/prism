"""Тесты загрузки банка, метрик и конфигурации генерации.

Два среза:
1. Контракты реального репозитория — YAML в metrics/editions/generation/tasks
   валидны и согласованы между собой (это и есть «прехук» целостности данных).
2. Логика — applicable_axes (метод модели) на синтетических случаях.

Агрегация Q вынесена в слой скоринга — её тесты в test_quality.py.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from harness.bank.tasks import load_tasks
from harness.generate.config import load_edition, load_generation
from harness.schemas.generation import Edition
from harness.score.metrics import load_constitution, load_protocol_l1
from harness.score.quality import SCORER_TO_AXIS

# ── фикстуры: грузим реальные контракты один раз ─────────────────────────────


@pytest.fixture(scope="module")
def const():
    return load_constitution()


@pytest.fixture(scope="module")
def proto():
    return load_protocol_l1()


@pytest.fixture(scope="module")
def tasks():
    return load_tasks(release="prism-1.0-0626")


# ── конституция ──────────────────────────────────────────────────────────────


def test_constitution_axes(const):
    assert list(const.axes) == ["S", "M", "O", "P"]


def test_constitution_scale(const):
    assert const.valid_scores == [0, 2, 4, 6, 8, 10]


def test_constitution_q_rule(const):
    assert const.q_formula == "mean_of_applicable"
    assert const.q_primary_result == "vector"


def test_applicable_axes_category_a_excludes_p(const):
    assert const.applicable_axes("A") == ["S", "M", "O"]


def test_applicable_axes_category_b_all(const):
    assert const.applicable_axes("B") == ["S", "M", "O", "P"]


# ── протокол L1 ──────────────────────────────────────────────────────────────


def test_l1_axes_match_constitution(const, proto):
    """Протокол не выдумывает осей сверх конституции."""
    assert set(proto.axes) == set(const.axes)


def test_l1_reachable_subset_of_scale(const, proto):
    """Достижимые значения каждой оси — подмножество общей шкалы."""
    for axis in proto.axes:
        assert set(proto.reachable(axis)) <= set(const.valid_scores), axis


def test_l1_scoring_scores_in_scale(const, proto):
    """Каждый балл в scoring.table — из общей шкалы."""
    for axis in proto.axes:
        assert {r.score for r in proto.scoring(axis).table} <= set(const.valid_scores), axis


def test_l1_direction_valid(proto):
    for axis in proto.axes:
        assert proto.scoring(axis).direction in {"lower_is_better", "higher_is_better"}, axis


def test_l1_o_weights_positive(proto):
    weights = proto.o_weights()
    assert weights, "white_list O пуст"
    assert all(w > 0 for w in weights.values())


def test_l1_o_unreachable_zero(proto):
    """Машина не ставит O=0 — это суждение Уровня 2 (см. протокол)."""
    assert 0 not in proto.reachable("O")


# ── единый движок score_for (обе оси направления) ────────────────────────────


def test_score_for_lower_is_better(proto):
    """S: меньше причин → выше балл; else-строка для >6."""
    s = proto.scoring("S")
    assert [s.score_for(n) for n in (0, 1, 2, 3, 6, 7)] == [10, 8, 6, 6, 4, 2]


def test_score_for_higher_is_better(proto):
    """M: больше доля → выше балл; exclusive >0 и хвостовой else=0."""
    m = proto.scoring("M")
    assert [m.score_for(x) for x in (1.0, 0.9, 0.6, 0.5)] == [10, 8, 6, 4]
    assert m.score_for(0.001) == 2  # > 0% (exclusive)
    assert m.score_for(0.0) == 0  # else: 0% / не исполнился


# ── задачи ───────────────────────────────────────────────────────────────────


def test_tasks_loaded(tasks):
    a_ids = [t.id for t in tasks if t.category == "A"]
    b_ids = [t.id for t in tasks if t.category == "B"]
    # Набор задач растёт — точный список не пиним, проверяем инварианты.
    assert a_ids and b_ids  # обе категории присутствуют
    assert all(i.startswith("A") for i in a_ids)
    assert all(i.startswith("B") for i in b_ids)


def test_fixed_prism_10_packages():
    from harness import PRISM
    from harness.bank import releases

    release = "prism-1.0-0626"
    assert releases.defaults(PRISM).legacy_release == release
    tasks = load_tasks(release=release)
    assert [t.id for t in tasks] == [
        *(f"A{i}" for i in range(1, 16)),
        *(f"B{i}" for i in range(1, 21)),
    ]
    assert {t.dir for t in tasks} == {
        p.parent for p in (PRISM / "tasks/prism-1/1.0").glob("category_*/*/task.yaml")
    }


def test_tasks_category_filter():
    a = load_tasks(category="A", release="prism-1.0-0626")
    assert len(a) == 15 and all(t.category == "A" for t in a)
    b = load_tasks(category="B")
    assert b and all(t.category == "B" for t in b)


def test_all_a_tasks_testable(tasks):
    """У всех задач A есть скрытые тесты и паттерны entry point (A1 — через __table__)."""
    for t in tasks:
        if t.category != "A":
            continue
        assert t.testable, t.id
        assert t.tests.entry_point_patterns, f"{t.id}: нет паттернов entry point"


def test_b_tasks_execution_kit(tasks):
    """У задач B — полный комплект исполнения (спека базы, фикстуры, проверки) + паттерны."""
    for t in tasks:
        if t.category != "B":
            continue
        assert t.testable, f"{t.id}: нет комплекта config_spec/fixtures/tests.bsl"
        assert t.entry_point_patterns, f"{t.id}: нет паттернов entry point"


def test_all_a_tasks_have_canonical(tasks):
    """У каждой задачи есть эталон (его когерентность проверяет prism check)."""
    for t in tasks:
        assert t.canonical is not None and t.canonical.exists(), t.id


# ── издание и генерация ──────────────────────────────────────────────────────


def test_edition_core():
    core = load_edition("core")
    assert core.mode == "single-shot"
    assert core.context == "agentic"  # кат. B: агентный сбор метаданных
    assert set(core.scorers) <= set(SCORER_TO_AXIS), "неизвестный скорер в издании"


def test_generation_catalog():
    from harness.generate.adapters.registry import ADAPTERS

    gen = load_generation()
    # Каталог моделей меняется — конкретные модели не пиним, проверяем структуру.
    # Набор адаптеров берём из реестра (единый источник), чтобы тест не устаревал.
    known_adapters = set(ADAPTERS)
    assert gen.models  # каталог не пуст
    for key, m in gen.models.items():
        assert m.id and m.access.adapter in known_adapters, key
    assert set(gen.prompts) == {"B"}


def test_generation_params_cover_models():
    """Числовые параметры заданы для каждой модели каталога."""
    gen = load_generation()
    assert set(gen.params["model_params"]) == set(gen.models)


# ── валидация Pydantic ───────────────────────────────────────────────────────


def test_edition_missing_field_rejected():
    """Битый контракт издания падает на загрузке, а не глубоко в раннере."""
    with pytest.raises(ValidationError):
        Edition(name="x", mode="single-shot")  # нет context/scorers/leaderboard_view


def test_task_authors():
    from harness.bank.tasks import load_tasks
    from harness.schemas.tasks import TaskAuthor

    task = next(t for t in load_tasks(release="prism-1.1-1226") if t.id == "P1-1-001")
    assert task.authors == [TaskAuthor(name="Данила Андреев", github="https://github.com/4dand")]
    assert TaskAuthor(name="Автор").github is None
    with pytest.raises(ValidationError):
        TaskAuthor(name=" ")
    with pytest.raises(ValidationError):
        TaskAuthor(name="Автор", github="https://github.com/example/repo")


def test_legacy_imports_reference_the_same_loaders():
    from harness import PRISM, loaders
    from harness.bank.tags import load_tags_vocab
    from harness.bank.tasks import Task
    from harness.score.metrics import load_error_taxonomy

    assert loaders.PRISM == PRISM
    assert loaders.Task is Task
    assert loaders.load_tasks is load_tasks
    assert loaders.load_tags_vocab is load_tags_vocab
    assert loaders.load_generation is load_generation
    assert loaders.load_edition is load_edition
    assert loaders.load_protocol_l1 is load_protocol_l1
    assert loaders.load_constitution is load_constitution
    assert loaders.load_error_taxonomy is load_error_taxonomy


def test_legacy_schema_and_yaml_imports():
    from harness import loaders
    from harness.schemas.releases import MetadataSearch
    from harness.utils.yaml import read_yaml

    assert loaders.MetadataSearch is MetadataSearch
    assert loaders.read_yaml is read_yaml
    assert set(loaders.__all__) == {name for name in vars(loaders) if not name.startswith("_")}
