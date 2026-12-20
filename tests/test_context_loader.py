"""Тесты агентного context loader — офлайн, на сценарном фейк-адаптере (без сети/ключей).

Адаптер отдаёт заранее заготовленную цепочку tool-calls; провайдер настоящий
(SpecMetadataProvider над маленьким спеком). Проверяем: сбор контекста по
get_object_structure, завершение по finish_research, лимит объектов, отсутствие
tool_calls = досрочный конец, сбой адаптера, и что игнор «не найден» не попадает в контекст.
"""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from harness.generate.context import AgenticContextLoader, SpecMetadataProvider
from harness.generate.types import LLMResult, ToolCall

SPEC = {
    "catalogs": {"Склады": {"hierarchical": False}, "Номенклатура": {"hierarchical": True}},
    "accumulation_registers": {
        "ТоварыНаСкладах": {
            "register_type": "Balance",
            "dimensions": {"Склад": {"type": "СправочникСсылка.Склады"}},
            "resources": {"ВНаличии": {"type": "Число", "length": 15, "precision": 3}},
        }
    },
}


def _tc(call_id: str, tool: str, **args) -> ToolCall:
    return ToolCall(id=call_id, function={"name": tool, "arguments": json.dumps(args)})


class ScriptedAdapter:
    """Фейк-адаптер: отдаёт LLMResult из очереди, игнорируя вход; считает вызовы."""

    name = "scripted"
    supports_seed = True
    supports_tools = True

    def __init__(self, script):
        self._script = list(script)
        self.calls = 0

    def chat(self, model_id, messages, **kw) -> LLMResult:
        self.calls += 1
        return self._script.pop(0)


def _result(tool_calls=None, content="", ok=True, tokens=10):
    return LLMResult(
        success=ok,
        content=content,
        tool_calls=tool_calls,
        tokens_total=tokens,
        error=None if ok else "boom",
    )


def test_agent_collects_structure_then_finishes():
    adapter = ScriptedAdapter(
        [
            _result([_tc("a", "search_objects", query="товар")]),
            _result([_tc("b", "get_object_structure", name="РегистрНакопления.ТоварыНаСкладах")]),
            _result([_tc("c", "finish_research", summary="беру ТоварыНаСкладах")]),
        ]
    )
    loader = AgenticContextLoader(adapter, SpecMetadataProvider(SPEC), "model")
    r = loader.load("получить остатки")
    assert r.success and r.iterations == 3 and r.tool_calls == 3
    assert r.objects_loaded == ["РегистрНакопления.ТоварыНаСкладах"]
    assert "вид: остатки" in r.context_text and "ВНаличии (Число 15.3)" in r.context_text
    assert r.summary == "беру ТоварыНаСкладах"
    assert r.tokens == 30


def test_max_objects_limit_stops_early():
    adapter = ScriptedAdapter(
        [
            _result([_tc("1", "get_object_structure", name="Склады")]),
            _result([_tc("2", "get_object_structure", name="Номенклатура")]),
            _result([_tc("3", "get_object_structure", name="ТоварыНаСкладах")]),  # не дойдём
        ]
    )
    loader = AgenticContextLoader(adapter, SpecMetadataProvider(SPEC), "model", max_objects=2)
    r = loader.load("задача")
    assert len(r.objects_loaded) == 2 and adapter.calls == 2  # остановились на лимите


def test_no_tool_calls_ends_loop():
    adapter = ScriptedAdapter([_result(content="готов писать код", tool_calls=None)])
    r = AgenticContextLoader(adapter, SpecMetadataProvider(SPEC), "model").load("задача")
    assert r.success and r.objects_loaded == [] and r.context_text == ""


def test_unknown_object_not_added_to_context():
    adapter = ScriptedAdapter(
        [
            _result([_tc("x", "get_object_structure", name="ВымышленныйРегистр")]),
            _result([_tc("y", "finish_research", summary="ничего не нашёл")]),
        ]
    )
    r = AgenticContextLoader(adapter, SpecMetadataProvider(SPEC), "model").load("задача")
    assert r.objects_loaded == [] and r.context_text == ""  # «не найден» в контекст не идёт


def test_adapter_failure_propagates():
    adapter = ScriptedAdapter([_result(ok=True, tool_calls=None) if False else _result(ok=False)])
    r = AgenticContextLoader(adapter, SpecMetadataProvider(SPEC), "model").load("задача")
    assert not r.success and r.error == "boom"


def test_rate_limit_during_metadata_search_is_retried(monkeypatch):
    from harness.generate.adapters.retry import with_retry as original
    from harness.generate.context import loader as module

    monkeypatch.setattr(
        module, "with_retry", lambda call, **kw: original(call, retries=1, sleep=lambda _: None)
    )
    adapter = ScriptedAdapter(
        [
            LLMResult.failure("HTTP 429: rate limit"),
            _result([_tc("x", "get_object_structure", name="Склады")]),
            _result([_tc("y", "finish_research", summary="готово")]),
        ]
    )
    result = AgenticContextLoader(adapter, SpecMetadataProvider(SPEC), "model").load("задача")
    assert result.success and result.objects_loaded == ["Склады"]
    assert adapter.calls == 3
    assert any(item["kind"] == "api_error" for item in result.trace)


def test_bom_catalog_materials_reach_generation_context():
    task = Path(__file__).resolve().parents[1] / "tasks/prism-1/1.1/P1-1-003_bom-explosion"
    spec = yaml.safe_load((task / "config_spec.yaml").read_text(encoding="utf-8"))
    adapter = ScriptedAdapter(
        [
            _result([_tc("1", "get_object_structure", name="Справочник.Спецификации")]),
            _result([_tc("2", "finish_research", summary="готово")]),
        ]
    )
    result = AgenticContextLoader(adapter, SpecMetadataProvider(spec), "model").load(
        yaml.safe_load((task / "task.yaml").read_text(encoding="utf-8"))["prompt"]
    )
    assert result.success
    assert "КоличествоВыхода (Число 15.3)" in result.context_text
    assert "табличная часть Материалы" in result.context_text
    assert "Материал (СправочникСсылка.Номенклатура)" in result.context_text
    assert "Количество (Число 15.3)" in result.context_text
    assert "СпецификацииПоставщиков" not in result.context_text


def _batch_loader(script, **kw):
    from harness.generate.context.batch import BatchSpecProvider
    from harness.generate.context.batch_loader import BatchContextLoader

    return BatchContextLoader(
        ScriptedAdapter(script),
        BatchSpecProvider(SPEC),
        "model",
        system_prompt="Поиск метаданных",
        user_template="{task}",
        **kw,
    )


def _batch(*names, finish=False):
    return _tc("b", "get_object_structures", names=list(names), finish=finish)


def test_batch_independent_runs_and_aliases():
    from harness.generate.context.discovery import discovery_stats

    step = _result([_batch("Склады", "Справочник.Склады", "Номенклатура", finish=True)])
    loader = _batch_loader([step, step])
    for _ in range(2):
        r = loader.load("тест")
        assert r.stop_reason == "finish_research" and r.iterations == 1
        assert r.objects_loaded == ["Справочник.Склады", "Справочник.Номенклатура"]
        assert r.context_text.count("Справочник.Склады") == 1
        stats = discovery_stats(r.trace)
        assert stats["calls"] == 1 and stats["structures"] == 3
        assert stats["repeated_objects"] == 1 and stats["unique_objects"] == 2


def test_batch_failure_can_be_corrected():
    r = _batch_loader(
        [
            _result([_batch("Склады", "Нет", finish=True)]),
            _result([_tc("f", "finish_research"), _batch("Номенклатура")]),
        ]
    ).load("тест")
    assert r.iterations == 2 and r.stop_reason == "finish_research"
    assert len(r.objects_loaded) == 2 and "Нет" not in r.context_text
    assert r.trace[1]["items"][1]["missing"]


def test_batch_limits():
    r = _batch_loader(
        [
            _result([_batch("Склады")]),
            _result([_batch("Номенклатура", "ТоварыНаСкладах", finish=True)]),
        ],
        max_objects=2,
    ).load("тест")
    assert r.stop_reason == "object_limit" and len(r.objects_loaded) == 2
    assert "ТоварыНаСкладах" not in r.context_text
    r = _batch_loader([_result([_batch("Склады", finish=True)])], max_context_chars=2).load("тест")
    assert r.stop_reason == "character_limit" and not r.context_text


def test_batch_bad_arguments_and_unknown_tool():
    for args in (
        {"names": "Склады"},
        {"names": []},
        {"names": [{}]},
        {"names": ["Склады"], "finish": "false"},
        {"names": ["Склады"] * 6},
    ):
        r = _batch_loader(
            [
                _result([_tc("a", "get_object_structures", **args)]),
                _result([_tc("s", "get_object_structure", name="Склады")]),
            ],
            max_iterations=2,
        ).load("тест")
        assert not r.objects_loaded and r.stop_reason == "round_limit"
        assert not r.trace[1]["items"]


def test_normalized_name_search_is_opt_in():
    from harness.generate.context.batch import BatchSpecProvider

    spec = {"catalogs": {"РасчётыСКлиентами": {}}}
    args = {"query": "расчеты с клиентами"}
    assert SpecMetadataProvider(spec).call("search_objects", args).startswith("(")
    assert BatchSpecProvider(spec).call("search_objects", args) == "Справочник.РасчётыСКлиентами"


def test_batch_parallel_calls_keep_one_reply_per_call():
    loader = _batch_loader(
        [
            _result([_tc("a", "list_objects"), _batch("Склады", "Справочник.Склады")]),
            _result([_tc("c", "finish_research")]),
        ]
    )
    chat = loader.adapter.chat

    def inspect(model_id, messages, **kwargs):
        if len(messages) > 2:
            replies = [m for m in messages if m.role == "tool"]
            assert [m.tool_call_id for m in replies] == ["a", "b"]
            assert "Уже загружено" in replies[-1].content
        return chat(model_id, messages, **kwargs)

    loader.adapter.chat = inspect
    r = loader.load("тест")
    assert r.iterations == 2 and r.stop_reason == "finish_research"
    assert "Уже загружено" not in r.context_text


def test_search_trace_records_output_cutoff():
    result = _result(content="Незавершённый ответ")
    result.finish_reason = "length"
    adapter = ScriptedAdapter([result])
    run = AgenticContextLoader(adapter, SpecMetadataProvider(SPEC), "model").load("задача")
    assert run.trace[0]["finish_reason"] == "length"


def test_batch_search_fields_full_names_and_ambiguity():
    from harness.generate.context.batch import BatchSpecProvider

    spec = {
        "catalogs": {"Счёт": {"attributes": {"Срок": {}}}, "Счет": {}},
        "documents": {"Оплата": {"tabular_sections": {"Товары": {"attributes": {"Цена": {}}}}}},
        "information_registers": {
            "Условия": {"resources": {"Оплата": {}}, "dimensions": {"Срок": {}}}
        },
    }
    provider = BatchSpecProvider(spec)

    def search(query):
        return provider.call("search_objects", {"query": query})

    assert search("документ. оплата") == "Документ.Оплата"
    assert search("Оплата") == "Документ.Оплата"
    assert search("цена").splitlines()[1:] == ["Документ.Оплата"]
    assert search("срок").splitlines()[1:] == ["РегистрСведений.Условия", "Справочник.Счёт"]
    assert provider._resolve("СЧЕТ") is None
    assert provider._resolve("документ. оплата") == ("documents", "Оплата")
    assert provider._resolve("Счет") == ("catalogs", "Счет")
    assert SpecMetadataProvider(spec).call("search_objects", {"query": "Цена"}).startswith("(")


def test_batch_search_skips_enum_values_when_searching_fields():
    from harness.generate.context.batch import BatchSpecProvider

    provider = BatchSpecProvider(
        {
            "enums": {"Статусы": ["Новый", "Закрыт"]},
            "documents": {"Заказ": {"attributes": {"Срок": {}}}},
        }
    )

    def search(query):
        return provider.call("search_objects", {"query": query})

    assert search("Новый").startswith("(ничего не найдено")
    assert search("Срок").splitlines()[1:] == ["Документ.Заказ"]
    assert search("Статус") == "Перечисление.Статусы"
    batch = provider.load_batch({"names": ["Статусы"]}, [], [], 10, 1000)
    assert "значения: Новый, Закрыт" in batch.text


def test_batch_repeat_search_is_scoped_to_attempt():
    from harness.generate.context.discovery import discovery_stats

    loader = _batch_loader(
        [
            _result([_tc("1", "search_objects", query="склад")]),
            _result([_tc("2", "search_objects", query="СК ЛАД")]),
            _result([_batch("Склады", finish=True)]),
            _result([_tc("3", "search_objects", query="Склад")]),
            _result(content="готово"),
        ]
    )
    result = loader.load("тест")
    assert result.trace[3]["repeat_of"] == 1
    assert result.trace[1]["result"] == result.trace[3]["result"]
    assert discovery_stats(result.trace, result.stop_reason)["duplicate_calls"] == 1
    assert not loader.load("ещё").trace[1].get("duplicate")
