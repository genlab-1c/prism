"""Тесты оркестратора генерации — офлайн, на сценарном адаптере (без сети/ключей).

Проверяем: категория B end-to-end (агент собрал контекст → код кандидата → запись
в схему результатов), категория A без контекста, и арифметику детерминизма.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from harness.generate.hashing import compare_hashes, compute_hash, normalize_code
from harness.generate.runner.engine import GenerationRunner
from harness.generate.types import LLMResult, ToolCall
from harness.loaders import ModelAccess, ModelEntry


def _tc(call_id: str, tool: str, **args) -> ToolCall:
    return ToolCall(id=call_id, function={"name": tool, "arguments": json.dumps(args)})


def _res(content="", tool_calls=None, tokens=10):
    return LLMResult(success=True, content=content, tool_calls=tool_calls, tokens_total=tokens)


# Тестовый каталог моделей — тесты не зависят от живого generation/models.yaml
# (claude — без seed, gpt — с seed, чтобы покрыть обе ветки).
_TEST_MODELS = {
    "claude": ModelEntry(
        id="test/claude",
        name="Claude",
        vendor="anthropic",
        access=ModelAccess(adapter="openrouter"),
        capabilities={"supports_seed": False, "supports_tools": True},
    ),
    "gpt": ModelEntry(
        id="test/gpt",
        name="GPT",
        vendor="openai",
        access=ModelAccess(adapter="openrouter"),
        capabilities={"supports_seed": True, "supports_tools": True},
    ),
}
_TEST_PARAMS = {
    "max_tokens": 4096,
    "concurrency": 4,
    "model_params": {
        "claude": {"temperature": 0.0, "runs": 1},
        "gpt": {"temperature": 0.1, "seeds": [178]},
    },
}


def _runner(**kw) -> GenerationRunner:
    """GenerationRunner с тестовым каталогом — независимо от живого generation/."""
    return GenerationRunner(models=_TEST_MODELS, params=_TEST_PARAMS, **kw)


class ScriptedAdapter:
    name = "scripted"
    supports_seed = True
    supports_tools = True

    def __init__(self, script):
        self._script = list(script)

    def chat(self, model_id, messages, **kw) -> LLMResult:
        return self._script.pop(0)


CODE = "```bsl\nФункция ПолучитьОстатки() Экспорт\nКонецФункции\n```"


def test_determinism_math():
    h = compute_hash(CODE)
    assert compare_hashes([h, h, h]) == {
        "total_runs": 3,
        "unique_count": 1,
        "match_rate": 1.0,
        "most_common_hash": h,
        "most_common_count": 3,
    }
    mixed = compare_hashes([h, h, "g"])
    assert mixed["unique_count"] == 2 and abs(mixed["match_rate"] - 2 / 3) < 1e-9
    # нормализация: обёртка markdown-блока и хвостовой текст не влияют на хеш кода
    assert compute_hash(CODE) == compute_hash(CODE + "\n\n")
    assert normalize_code(CODE).startswith("Функция ПолучитьОстатки")


def test_category_b_end_to_end(monkeypatch):
    # сценарий claude: агент (list → structure → finish) + один codegen-прогон
    script = [
        _res(tool_calls=[_tc("1", "list_objects")]),
        _res(
            tool_calls=[_tc("2", "get_object_structure", name="РегистрНакопления.ТоварыНаСкладах")]
        ),
        _res(tool_calls=[_tc("3", "finish_research", summary="беру ТоварыНаСкладах")]),
        _res(content=CODE),
    ]
    runner = _runner(adapter_factory=lambda key, entry: ScriptedAdapter(script))
    exp = runner.run_experiment("B", model_keys=["claude"], task_ids=["B1"], write=False)

    assert exp.tasks_count == 1 and len(exp.task_results) == 1
    tr = exp.task_results[0]
    assert tr.context_loaded and tr.context_objects == ["РегистрНакопления.ТоварыНаСкладах"]
    assert len(tr.runs) == 1  # claude: runs=1, без seed
    assert tr.runs[0].seed is None
    assert tr.runs[0].response == CODE and tr.runs[0].response_hash
    assert tr.determinism.total_runs == 1 and tr.determinism.match_rate == 1.0


def test_category_a_no_context():
    runner = _runner(adapter_factory=lambda key, entry: ScriptedAdapter([_res(content=CODE)]))
    exp = runner.run_experiment("A", model_keys=["claude"], task_ids=["A1"], write=False)
    tr = exp.task_results[0]
    assert tr.context_loaded is False and tr.context_objects == []
    assert tr.runs[0].response == CODE


def test_seeds_used_for_seed_capable_model():
    # gpt: supports_seed=true, seeds=[178] → seed уходит в прогон
    runner = _runner(adapter_factory=lambda key, entry: ScriptedAdapter([_res(content=CODE)]))
    exp = runner.run_experiment("A", model_keys=["gpt"], task_ids=["A1"], write=False)
    assert exp.task_results[0].runs[0].seed == 178


# ── потребление полей издания/модели (правило «нет мёртвых строк») ──────────────


def _entry(**caps):
    from harness.loaders import ModelAccess, ModelEntry

    return ModelEntry(
        id="m", name="M", vendor="v", access=ModelAccess(adapter="openrouter"), capabilities=caps
    )


def test_context_mode_must_be_agentic():
    from harness.loaders import load_tasks

    runner = _runner(adapter_factory=lambda k, e: ScriptedAdapter([]))
    task = next(t for t in load_tasks(category="B"))
    with pytest.raises(NotImplementedError):
        runner._gather_context(task, _entry(supports_tools=True), ScriptedAdapter([]), "flat")


def test_supports_tools_gates_agentic_context():
    from harness.loaders import load_tasks

    runner = _runner(adapter_factory=lambda k, e: ScriptedAdapter([]))
    task = next(t for t in load_tasks(category="B"))
    # без поддержки инструментов навигация невозможна → контекст пустой, адаптер не зовётся
    ctx = runner._gather_context(
        task, _entry(supports_tools=False, context_window=1000), ScriptedAdapter([]), "agentic"
    )
    assert ctx.success and ctx.objects_loaded == []


def test_cli_generate_parses():
    from harness.cli import build_parser

    args = build_parser().parse_args(["generate", "--category", "B", "--models", "claude"])
    assert args.command == "generate" and args.category == "B"
    assert args.edition == "core" and args.models == ["claude"]


# ── чекпойнт / resume / кап стоимости (write=True во временную папку) ──────────


class CountingAdapter:
    """Адаптер-счётчик: фиксирует число вызовов chat в общий список."""

    name = "counting"
    supports_seed = False
    supports_tools = False

    def __init__(self, counter):
        self._counter = counter

    def chat(self, model_id, messages, **kw):
        self._counter.append(model_id)
        return _res(content=CODE)


def test_checkpoint_writes_parts_and_final(tmp_path):
    runner = _runner(adapter_factory=lambda k, e: CountingAdapter([]), results_dir=tmp_path)
    exp = runner.run_experiment("A", model_keys=["claude"], task_ids=["A1", "A2"])
    assert (tmp_path / f"{exp.experiment_name}.json").exists()  # финал собран
    parts = list((tmp_path / f"{exp.experiment_name}.parts").glob("*.json"))
    for part in parts:
        assert json.loads(part.read_text())["runs"][0]["runtime"]["python_version"]
    assert {p.stem for p in parts} == {"A1__claude", "A2__claude"}  # чекпойнт на пару


def test_resume_skips_completed_pairs(tmp_path):
    calls: list[str] = []
    runner = _runner(adapter_factory=lambda k, e: CountingAdapter(calls), results_dir=tmp_path)
    exp = runner.run_experiment("A", model_keys=["claude"], task_ids=["A1", "A2"])
    assert len(calls) == 2  # обе пары сгенерены

    calls.clear()
    again = runner.run_experiment(
        "A", model_keys=["claude"], task_ids=["A1", "A2"], resume=exp.experiment_name
    )
    assert calls == []  # всё готово → сети нет
    assert len(again.task_results) == 2  # но результат полный


def test_rebuild_from_parts_unions_all_models(tmp_path):
    # одна модель → дозапуск второй через resume (как --models на отдельный канал)
    runner = _runner(adapter_factory=lambda k, e: CountingAdapter([]), results_dir=tmp_path)
    first = runner.run_experiment("A", model_keys=["claude"], task_ids=["A1", "A2"])
    runner.run_experiment(
        "A", model_keys=["gpt"], task_ids=["A1", "A2"], resume=first.experiment_name
    )
    # рулон отражает только пары последнего прогона (gpt) — а .parts держат обе модели
    rolled = json.loads((tmp_path / f"{first.experiment_name}.json").read_text(encoding="utf-8"))
    assert {t["model_id"] for t in rolled["task_results"]} == {"test/gpt"}

    exp = runner.rebuild_from_parts(first.experiment_name)
    assert len(exp.task_results) == 4  # 2 модели × 2 задачи из всех .parts
    assert {t.model_id for t in exp.task_results} == {"test/claude", "test/gpt"}
    assert exp.models_used == ["Claude", "GPT"]  # порядок каталога
    # записанный рулон тоже полный
    reread = json.loads((tmp_path / f"{first.experiment_name}.json").read_text(encoding="utf-8"))
    assert len(reread["task_results"]) == 4


def test_max_cost_cap_skips_all(tmp_path):
    calls: list[str] = []
    runner = _runner(
        adapter_factory=lambda k, e: CountingAdapter(calls), results_dir=tmp_path, max_cost=0.0
    )
    exp = runner.run_experiment("A", model_keys=["claude"], task_ids=["A1", "A2"])
    assert calls == [] and exp.task_results == []  # кап=0 → ни одного вызова


def test_leaderboard_view_ranks_models(capsys):
    from harness.orchestrate import print_report

    result = {
        "leaderboard_view": "quality",
        "tasks": [
            {
                "task_id": "B1",
                "model_id": "a",
                "model_name": "Alpha",
                "runs": [
                    {
                        "run_index": 0,
                        "scores": {"S": 10, "M": 10, "O": 10, "P": 10, "Q": 10.0},
                        "detail": {},
                    }
                ],
            },
            {
                "task_id": "B1",
                "model_id": "b",
                "model_name": "Beta",
                "runs": [
                    {
                        "run_index": 0,
                        "scores": {"S": 10, "M": 0, "O": 6, "P": 0, "Q": 4.0},
                        "detail": {},
                    }
                ],
            },
        ],
    }
    print_report(result, Path("/nonexistent.json"))  # лидерборд — вывод по умолчанию
    out = capsys.readouterr().out
    assert "Лидерборд" in out
    assert out.index("Alpha") < out.index("Beta")  # Alpha (Q̄=10) выше Beta (Q̄=4)
