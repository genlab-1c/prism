"""Проверка протокола PRISM-1.1 без сети."""

import json
from types import SimpleNamespace

import pytest
import yaml

from harness import PRISM
from harness.bank.tasks import load_tasks
from harness.evaluation.orchestrate import _score_optimization
from harness.evaluation.protocol import stages
from harness.generate.adapters.openai_compat import OpenAICompatAdapter
from harness.generate.adapters.transport import HttpResponse
from harness.generate.runner.engine import GenerationRunner
from harness.score.metrics import evaluation_for

RELEASE = "prism-1.1-1226"


class Wire:
    def __init__(self):
        self.requests = []

    def request(self, method, url, *, json, **kwargs):
        self.requests.append(json)
        msg = {"content": "Функция Тест() Экспорт\nКонецФункции"}
        if "tools" in json:
            tools = {t["function"]["name"] for t in json["tools"]}
            batch = "get_object_structures" in tools
            assert batch != ("get_object_structure" in tools)
            msg = {
                "tool_calls": [
                    {
                        "id": str(i),
                        "function": {
                            "name": "get_object_structures" if batch else "get_object_structure",
                            "arguments": '{"names":["Справочник.Номенклатура"]}'
                            if batch
                            else '{"name":"Справочник.Номенклатура"}',
                        },
                    }
                    for i in range(2)
                ]
                + [{"id": "end", "function": {"name": "finish_research", "arguments": "{}"}}]
            }
        return HttpResponse(200, {"choices": [{"message": msg}]}, "")


def test_openrouter_request_and_trace(tmp_path):
    wire = Wire()
    adapter = OpenAICompatAdapter("https://openrouter.ai/api/v1", transport=wire)
    runner = GenerationRunner(adapter_factory=lambda *_: adapter, results_dir=tmp_path)
    exp = runner.run_experiment(
        "B", ["gemini38_or"], ["P1-1-001"], release=RELEASE, runs=1, repeat_reason="тест"
    )
    run = exp.task_results[0].runs[0]
    search, code = wire.requests
    system = exp.prompt_profile["system"]
    assert search["max_tokens"] == 8192 and code["max_tokens"] == 65536
    assert "8.5.4" in system and "8.5.4.2072" not in system
    assert search["messages"][0]["content"] == exp.prompt_profile["metadata_search"]
    assert exp.prompt_profile["id"] == "atomic"
    assert exp.prompt_profile["version"] == "2.0.0"
    assert search["messages"][0]["role"] == "system" and search["temperature"] == 0
    assert code["messages"] == run.generation_messages
    first, second = code["messages"]
    assert first == {
        "role": "system",
        "content": system + "\n\n# Метаданные конфигурации:\n" + run.context_trace[1]["result"],
    }
    assert second == {
        "role": "user",
        "content": next(t.prompt for t in load_tasks(release=RELEASE) if t.id == "P1-1-001"),
    }
    assert run.context_trace[2]["items"][0]["duplicate"] and len(run.context_objects) == 1
    assert run.context_stop == "finish_research"
    assert exp.audit["repeat_reason"] == "тест" and not exp.audit["missing"]
    path = tmp_path / (exp.experiment_name + ".json")
    payload = json.loads(path.read_text())
    payload["audit"]["packages"]["P1-1-001"]["tests.bsl"] = "changed"
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="пакет"):
        runner.run_experiment(
            "B", ["gemini38_or"], ["P1-1-001"], release=RELEASE, runs=1, resume=exp.experiment_name
        )


def test_json_execution_only_and_acceptance(tmp_path):
    task = next(t for t in load_tasks(release=RELEASE) if t.id == "P1-1-026")
    _, protocol = evaluation_for(RELEASE)
    score, detail = _score_optimization(
        task, "", protocol, tmp_path, SimpleNamespace(diagnostics=[])
    )
    assert score is None and detail["unmeasured"] == "no_execution_profile"
    assert "diagnostic" not in detail
    run = {"scores": dict(S=10, M=10, O=None, P=10), "detail": {"O": detail}}
    assert stages(run, min_o=protocol.acceptance.min_o)["accepted"]
    run["detail"]["O"] = {}
    assert not stages(run, min_o=protocol.acceptance.min_o)["accepted"]
    run["scores"]["O"] = 6
    assert stages(run, min_o=protocol.acceptance.min_o)["accepted"]
    run["scores"]["M"] = 7.5
    assert not stages(run, min_o=protocol.acceptance.min_o)["accepted"]


def test_release_identity_and_search_limits():
    from harness.bank.holdout import check_record

    legacy = load_tasks(release="prism-1.0-0626")
    assert [t.id for t in load_tasks()] == [t.id for t in load_tasks(release=RELEASE)]
    assert len(legacy) == 35
    assert all(t.metadata_search.rounds == 8 and t.metadata_search.structures == 5 for t in legacy)
    tasks = load_tasks(release=RELEASE)
    manifest = yaml.safe_load((PRISM / "releases" / f"{RELEASE}.yaml").read_text())
    assert len(tasks) == len(manifest["tasks"])
    for task in tasks:
        assert task.dir.name.startswith(task.id + "_")
        assert task.metadata_search.rounds == 12
        assert task.metadata_search.structures == 10
        assert task.metadata_search.unique_structures
    with pytest.raises(ValueError, match="вне открытого банка"):
        check_record({"release": RELEASE, "tasks": [{"task_id": "unregistered"}]})


def test_o_policy_independent_of_task_id(tmp_path):
    task = next(t for t in load_tasks(release=RELEASE) if not t.optimization_applicable)
    task = task.model_copy(update={"id": "renamed"})
    _, protocol = evaluation_for(RELEASE)
    score, detail = _score_optimization(
        task, "", protocol, tmp_path, SimpleNamespace(diagnostics=[])
    )
    assert score is None
    assert detail["unmeasured"] == "no_execution_profile"


def test_legacy_prompt_includes_one_block_with_repeated_structures(tmp_path):
    wire = Wire()
    adapter = OpenAICompatAdapter("https://openrouter.ai/api/v1", transport=wire)
    runner = GenerationRunner(adapter_factory=lambda *_: adapter, results_dir=tmp_path)
    exp = runner.run_experiment(
        "B", ["gemini38_or"], ["B1"], release="prism-1.0-0626", runs=1, write=False
    )
    run = exp.task_results[0].runs[0]
    search, code = wire.requests
    assert "tools" in search and "tools" not in code
    assert search["max_tokens"] == 4096
    assert len(run.context_objects) == 2
    structure = run.context_trace[1]["result"]
    first, second = code["messages"]
    assert (
        first["content"]
        == runner.prompts["B"]
        + "\n\n# Метаданные конфигурации:\n"
        + structure
        + "\n\n---\n\n"
        + structure
    )
    assert second["content"] == next(
        t.prompt for t in load_tasks(release="prism-1.0-0626") if t.id == "B1"
    )


def test_policy_threshold_and_missing_measurement():
    run = {"scores": dict(M=10, P=10, O=6), "detail": {}}
    assert stages(run, min_o=6)["accepted"]
    assert not stages(run, min_o=7)["accepted"]
    run["scores"]["O"] = None
    assert not stages(run, min_o=0)["accepted"]


def test_batch_search_wire(tmp_path):
    class BatchWire(Wire):
        def request(self, method, url, *, json, **kwargs):
            if "tools" not in json:
                return super().request(method, url, json=json, **kwargs)
            self.requests.append(json)
            tools = {t["function"]["name"]: t["function"] for t in json["tools"]}
            assert set(tools) == {
                "list_objects",
                "search_objects",
                "get_object_structures",
                "finish_research",
            }
            assert (
                tools["get_object_structures"]["parameters"]["properties"]["names"]["maxItems"]
                == 10
            )
            assert not tools["finish_research"]["parameters"]["required"]
            msg = {
                "tool_calls": [
                    {
                        "id": "batch",
                        "function": {
                            "name": "get_object_structures",
                            "arguments": '{"names":["Номенклатура"],"finish":true}',
                        },
                    }
                ]
            }
            return HttpResponse(200, {"choices": [{"message": msg}]}, "")

    wire = BatchWire()
    adapter = OpenAICompatAdapter("https://openrouter.ai/api/v1", transport=wire)
    runner = GenerationRunner(adapter_factory=lambda *_: adapter, results_dir=tmp_path)
    exp = runner.run_experiment("B", ["gemini38_or"], ["P1-1-001"], release=RELEASE, runs=2)
    assert exp.prompt_profile["context"]["strategy"] == dict(
        id="metadata-discovery-batch", version="2.0.0"
    )
    assert exp.prompt_profile["context"]["prompt"] == dict(profile="batch", version="2.0.0")
    assert exp.prompt_profile["params"] == dict(profile="atomic", version="2.0.0")
    assert len(wire.requests) == 4
    for search, code in zip(wire.requests[::2], wire.requests[1::2], strict=True):
        assert len(search["messages"]) == 2 and "finish=true" in search["messages"][0]["content"]
        assert "Справочник.Номенклатура" in code["messages"][0]["content"]


def test_kimi_code_research_temperature(tmp_path):
    from harness.evaluation.inference import audit_routes

    wire = Wire()
    adapter = OpenAICompatAdapter(
        "https://api.kimi.ai/coding/v1", transport=wire, reasoning_effort="high"
    )
    runner = GenerationRunner(adapter_factory=lambda *_: adapter, results_dir=tmp_path)
    exp = runner.run_experiment(
        "B",
        ["kimi-k3@kimi_code"],
        ["P1-1-001"],
        release="prism-1.1-1226-kimi-code",
        runs=2,
        write=False,
    )
    assert exp.prompt_profile["params"] == dict(profile="atomic", version="2.1.0")
    assert exp.prompt_profile["context"]["limits"]["temperature"] == 1
    assert len(wire.requests) == 4
    for search, code in zip(wire.requests[::2], wire.requests[1::2], strict=True):
        assert search["temperature"] == 1 and code["temperature"] == 1
        assert search["reasoning_effort"] == code["reasoning_effort"] == "high"
    assert audit_routes(exp.model_dump()) == {"direct": 2}
