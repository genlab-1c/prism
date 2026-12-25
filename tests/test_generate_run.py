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
from harness.schemas.generation import ModelAccess, ModelEntry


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
    exp = runner.run_experiment(
        "B", model_keys=["claude"], task_ids=["B1"], release="prism-1.0-0626", write=False
    )

    assert exp.tasks_count == 1 and len(exp.task_results) == 1
    tr = exp.task_results[0]
    assert tr.context_loaded and tr.context_objects == ["РегистрНакопления.ТоварыНаСкладах"]
    assert len(tr.runs) == 1  # claude: runs=1, без seed
    assert tr.runs[0].seed is None
    assert tr.runs[0].response == CODE and tr.runs[0].response_hash
    assert tr.determinism.total_runs == 1 and tr.determinism.match_rate == 1.0


def test_category_a_no_context():
    runner = _runner(adapter_factory=lambda key, entry: ScriptedAdapter([_res(content=CODE)]))
    exp = runner.run_experiment(
        "A", release="prism-1.0-0626", model_keys=["claude"], task_ids=["A1"], write=False
    )
    tr = exp.task_results[0]
    assert tr.context_loaded is False and tr.context_objects == []
    assert tr.runs[0].response == CODE


def test_seeds_used_for_seed_capable_model():
    # gpt: supports_seed=true, seeds=[178] → seed уходит в прогон
    runner = _runner(adapter_factory=lambda key, entry: ScriptedAdapter([_res(content=CODE)]))
    exp = runner.run_experiment(
        "A", release="prism-1.0-0626", model_keys=["gpt"], task_ids=["A1"], write=False
    )
    assert exp.task_results[0].runs[0].seed == 178


# ── потребление полей издания/модели (правило «нет мёртвых строк») ──────────────


def _entry(**caps):
    from harness.schemas.generation import ModelAccess, ModelEntry

    return ModelEntry(
        id="m", name="M", vendor="v", access=ModelAccess(adapter="openrouter"), capabilities=caps
    )


def test_context_mode_must_be_agentic():
    from harness.bank.tasks import load_tasks

    runner = _runner(adapter_factory=lambda k, e: ScriptedAdapter([]))
    task = next(t for t in load_tasks(category="B"))
    with pytest.raises(NotImplementedError):
        runner._gather_context(task, _entry(supports_tools=True), ScriptedAdapter([]), "flat")


def test_supports_tools_gates_agentic_context():
    from harness.bank.tasks import load_tasks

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
    exp = runner.run_experiment(
        "A", release="prism-1.0-0626", model_keys=["claude"], task_ids=["A1", "A2"]
    )
    assert (tmp_path / f"{exp.experiment_name}.json").exists()  # финал собран
    parts = list((tmp_path / f"{exp.experiment_name}.parts").glob("*.json"))
    for part in parts:
        assert json.loads(part.read_text())["runs"][0]["runtime"]["python_version"]
    assert {p.stem for p in parts} == {"A1__claude", "A2__claude"}  # чекпойнт на пару


def test_generate_progress_records_stages_and_saved_response(tmp_path):
    script = [
        _res(
            tool_calls=[_tc("1", "get_object_structure", name="РегистрНакопления.ТоварыНаСкладах")]
        ),
        _res(tool_calls=[_tc("2", "finish_research", summary="готово")]),
        _res(content=CODE),
    ]
    runner = _runner(
        adapter_factory=lambda k, e: ScriptedAdapter(script), results_dir=tmp_path, verbose=True
    )
    exp = runner.run_experiment(
        "B", model_keys=["claude"], task_ids=["B1"], release="prism-1.0-0626"
    )
    events = [
        json.loads(line)
        for line in (tmp_path / f"{exp.experiment_name}.events.jsonl").read_text().splitlines()
    ]
    assert {e["event"] for e in events} >= {"pair_start", "stage", "usage", "run_done", "pair_done"}
    assert any(e.get("stage", "").startswith("структура") for e in events)
    assert any(e["event"] == "run_done" and e["success"] for e in events)
    assert exp.task_results[0].runs[0].response == CODE
    assert all("response" not in e for e in events)  # полный ответ хранится только в чекпойнте


def test_resume_skips_completed_pairs(tmp_path):
    calls: list[str] = []
    runner = _runner(adapter_factory=lambda k, e: CountingAdapter(calls), results_dir=tmp_path)
    exp = runner.run_experiment(
        "A", release="prism-1.0-0626", model_keys=["claude"], task_ids=["A1", "A2"]
    )
    assert len(calls) == 2  # обе пары сгенерены

    calls.clear()
    again = runner.run_experiment(
        "A",
        release="prism-1.0-0626",
        model_keys=["claude"],
        task_ids=["A1", "A2"],
        resume=exp.experiment_name,
    )
    assert calls == []  # всё готово → сети нет
    assert len(again.task_results) == 2  # но результат полный


def test_rebuild_from_parts_unions_all_models(tmp_path):
    # одна модель → дозапуск второй через resume (как --models на отдельный канал)
    runner = _runner(adapter_factory=lambda k, e: CountingAdapter([]), results_dir=tmp_path)
    first = runner.run_experiment(
        "A", release="prism-1.0-0626", model_keys=["claude"], task_ids=["A1", "A2"]
    )
    runner.run_experiment(
        "A",
        release="prism-1.0-0626",
        model_keys=["gpt"],
        task_ids=["A1", "A2"],
        resume=first.experiment_name,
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
    exp = runner.run_experiment(
        "A", release="prism-1.0-0626", model_keys=["claude"], task_ids=["A1", "A2"]
    )
    assert calls == [] and exp.task_results == []  # кап=0 → ни одного вызова


def test_leaderboard_view_ranks_models(capsys):
    from harness.cli.reports import print_report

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


def test_runs_override_resumes_missing_attempts(tmp_path):
    calls: list[str] = []
    runner = _runner(adapter_factory=lambda k, e: CountingAdapter(calls), results_dir=tmp_path)
    first = runner.run_experiment(
        "A", release="prism-1.0-0626", model_keys=["claude"], task_ids=["A1"], runs=1
    )
    assert len(calls) == 1
    second = runner.run_experiment(
        "A",
        release="prism-1.0-0626",
        model_keys=["claude"],
        task_ids=["A1"],
        runs=3,
        resume=first.experiment_name,
    )
    assert len(calls) == 3
    assert [r.run_index for r in second.task_results[0].runs] == [0, 1, 2]
    runner.run_experiment(
        "A",
        release="prism-1.0-0626",
        model_keys=["claude"],
        task_ids=["A1"],
        runs=3,
        resume=first.experiment_name,
    )
    assert len(calls) == 3


def test_metadata_trace_is_per_run():
    script = []
    for _ in range(2):
        script.extend(
            [
                _res(
                    tool_calls=[
                        _tc("1", "get_object_structure", name="РегистрНакопления.ТоварыНаСкладах")
                    ]
                ),
                _res(tool_calls=[_tc("2", "finish_research", summary="готово")]),
                _res(content=CODE),
            ]
        )
    runner = _runner(adapter_factory=lambda k, e: ScriptedAdapter(script))
    exp = runner.run_experiment(
        "B", model_keys=["claude"], task_ids=["B1"], runs=2, write=False, release="prism-1.0-0626"
    )
    runs = exp.task_results[0].runs
    assert len(runs) == 2
    assert all(r.context_trace and r.context_objects and r.context_elapsed_time >= 0 for r in runs)
    assert all(any(e["kind"] == "tool" for e in r.context_trace) for r in runs)


def test_leaderboard_selects_release(monkeypatch, tmp_path):
    from harness.cli import reports
    from harness.evaluation import orchestrate

    auto = tmp_path / "results" / "auto"
    auto.mkdir(parents=True)
    old = auto / "experiment_B_old_auto_l1.json"
    new = auto / "experiment_B_new_auto_l1.json"

    def save(path, experiment, task, release=None):
        group = {
            "task_id": task,
            "model_id": "test",
            "model_name": "Test",
            "runs": [{"run_index": 0, "scores": {"Q": 8}}],
        }
        record = {"experiment_id": experiment, "tasks": [group]}
        if release:
            record["release"] = release
        path.write_text(json.dumps(record))

    save(old, "old", "B1", "prism-1.0-0626")
    save(new, "new", "P1-1-001", "prism-1.1-1226")
    empty = auto / "experiment_B_empty_auto_l1.json"
    empty.write_text(json.dumps({"release": "prism-1.1-1226", "tasks": []}))
    seen = []
    monkeypatch.setattr(orchestrate, "PRISM", tmp_path)
    monkeypatch.setattr(
        reports,
        "_print_one_leaderboard",
        lambda board, full: seen.append(board.path) if board.path else None,
    )
    assert reports.leaderboard_report(release="prism-1.1-1226") == [new]
    assert seen == [new]
    with pytest.raises(SystemExit):
        reports.leaderboard_report(old, release="prism-1.1-1226")
    legacy = auto / "experiment_B_legacy_auto_l1.json"
    save(legacy, "experiment_B_legacy", "B1")
    import os

    os.utime(old, (1000, 1000))
    os.utime(legacy, (2000, 2000))
    assert orchestrate.release_of(json.loads(legacy.read_text())) == "prism-1.0-0626"
    assert reports.leaderboard_report(legacy, release="prism-1.0-0626") == [legacy]
    first_a = auto / "experiment_A_first_auto_l1.json"
    save(first_a, "experiment_A_first", "A1")
    seen.clear()
    latest_b = max((old, legacy), key=lambda path: path.stat().st_mtime)
    assert reports.leaderboard_report(release="prism-1.0-0626") == [first_a, latest_b]
    assert seen == [first_a, latest_b]
    seen.clear()
    assert reports.leaderboard_report() == [new]
    assert seen == [new]


def test_failed_metadata_search_does_not_generate_code(tmp_path):
    calls = []

    class FailingAdapter:
        def chat(self, *args, **kwargs):
            calls.append(1)
            return LLMResult.failure("HTTP 403: unavailable")

    runner = _runner(adapter_factory=lambda key, entry: FailingAdapter(), results_dir=tmp_path)
    exp = runner.run_experiment(
        "B", release="prism-1.0-0626", model_keys=["claude"], task_ids=["B1"]
    )
    assert not exp.task_results and calls == [1]
    part = next((tmp_path / f"{exp.experiment_name}.parts").glob("*.json"))
    run = json.loads(part.read_text())["runs"][0]
    assert not run["success"] and not run["response"]
    assert run["error"].startswith("поиск метаданных:")


def test_budget_stops_between_runs_and_resume_charges_only_new_runs(tmp_path, monkeypatch):
    calls = []
    runner = _runner(
        adapter_factory=lambda *_: CountingAdapter(calls), results_dir=tmp_path, max_cost=1
    )
    monkeypatch.setattr(runner, "_cost", lambda *_: (0.25, 0.75, 1.0))
    args = dict(
        category="A", release="prism-1.0-0626", model_keys=["claude"], task_ids=["A1"], runs=3
    )
    exp = runner.run_experiment(**args)
    assert len(calls) == exp.total_cost == 1
    args["resume"] = exp.experiment_name
    for limit in (1, 2, 3, 3):
        runner.max_cost = limit
        exp = runner.run_experiment(**args)
        assert exp.total_cost == len(calls) == len(exp.task_results[0].runs) == limit


def test_resume_unknown_experiment_never_starts_requests(tmp_path):
    runner = _runner(
        adapter_factory=lambda *_: pytest.fail("Запрос к модели"), results_dir=tmp_path
    )
    with pytest.raises(ValueError, match="манифеста"):
        runner.run_experiment("A", ["claude"], ["A1"], release="prism-1.0-0626", resume="typo")


def test_resume_rejects_changed_system_prompt(tmp_path):
    runner = _runner(adapter_factory=lambda *_: CountingAdapter([]), results_dir=tmp_path)
    args = dict(
        category="B", model_keys=["claude"], task_ids=["P1-1-001"], release="prism-1.1-1226", runs=1
    )
    exp = runner.run_experiment(**args)
    import json

    path = tmp_path / f"{exp.experiment_name}.json"
    saved = json.loads(path.read_text())
    saved["prompt_profile"]["system"] = "Другой промпт"
    path.write_text(json.dumps(saved))
    with pytest.raises(ValueError, match="протокол"):
        runner.run_experiment(**args, resume=exp.experiment_name)


def test_estimate_uses_actual_output_limits_for_each_model(tmp_path):
    from harness.generate.usage.pricing import PriceTable

    pricing = PriceTable(
        prices={m.id: {"input": 1.0, "output": 4.0} for m in _TEST_MODELS.values()}
    )
    runner = _runner(results_dir=tmp_path, pricing=pricing)
    runner.params = {"max_tokens": 10000, "model_params": {"claude": {"max_tokens": 2500}}}
    estimate = runner.estimate("A", release="prism-1.0-0626", task_ids=["A1"], runs=2)
    assert estimate["by_model"] == pytest.approx({"test/claude": 0.04, "test/gpt": 0.10})
    assert estimate["total"] == 0.14
    assert not list(tmp_path.iterdir())
