import json

import pytest

from harness.generate.adapters.openai_compat import OpenAICompatAdapter
from harness.generate.adapters.transport import HttpResponse
from harness.generate.runner.engine import GenerationRunner
from harness.generate.runner.results import ExperimentResult
from harness.generate.usage.requests import TrialTransport, summarize_requests, trial_adapter


class Wire:
    def __init__(self):
        self.bodies = []

    def request(self, method, url, *, json, **kwargs):
        self.bodies.append(json)
        search = "tools" in json
        first = search and len(json["messages"]) == 2
        message = {"content": "BSL"}
        if search:
            name = "list_objects" if first else "finish_research"
            message = {"tool_calls": [{"id": name, "function": {"name": name, "arguments": "{}"}}]}
        return HttpResponse(
            200,
            {
                "id": f"request-{len(self.bodies)}",
                "provider": "one" if first else "two",
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 10,
                    "total_tokens": 110,
                    "prompt_tokens_details": {
                        "cached_tokens": 0 if first else 80,
                        "cache_write_tokens": 5,
                    },
                    "cost": 0.001 if search else 0.01,
                },
                "choices": [{"message": message}],
            },
        )


def test_trial_scoped_sessions_and_saved_usage(tmp_path):
    wire = Wire()
    adapter = OpenAICompatAdapter("https://example.test", "secret", wire)
    runner = GenerationRunner(adapter_factory=lambda *_: adapter, results_dir=tmp_path)
    args = dict(
        category="B",
        model_keys=["gemini38_or"],
        task_ids=["P1-1-001"],
        release="prism-1.1-1226",
        runs=2,
    )
    exp = runner.run_experiment(**args)
    assert adapter.transport is wire
    assert len(wire.bodies) == 6
    ids = [b["session_id"] for b in wire.bodies]
    assert ids == [ids[0]] * 3 + [ids[3]] * 3 and ids[0] != ids[3]
    assert wire.bodies[1]["messages"][:2] == wire.bodies[0]["messages"]
    assert wire.bodies[0]["messages"] == wire.bodies[3]["messages"]
    saved = json.loads((tmp_path / (exp.experiment_name + ".json")).read_text())
    assert saved["api_usage"]["openrouter"]["metadata"] == dict(
        requests=4,
        cache_known=4,
        tokens_cached=160,
        tokens_fresh=240,
        cache_read_ratio=0.4,
        write_known=4,
        tokens_cache_write=20,
        cost_known=4,
        rub_known=0,
        known_cost_rub=None,
        known_cost_usd=0.004,
    )
    assert saved["api_usage"]["openrouter"]["code"]["known_cost_usd"] == 0.02
    run = saved["task_results"][0]["runs"][0]
    assert run["tokens_cached"] == 80
    assert [row["provider"] for row in run["api_requests"]] == ["one", "two", "two"]
    assert [row["tokens_cached"] for row in run["context_trace"] if row["kind"] == "model"] == [
        0,
        80,
    ]
    assert "secret" not in str(run["api_requests"])
    resumed = runner.run_experiment(**args, resume=exp.experiment_name)
    assert len(wire.bodies) == 6 and resumed.api_usage == exp.api_usage
    saved.pop("api_usage")
    for run in saved["task_results"][0]["runs"]:
        run.pop("api_requests")
    old = ExperimentResult.model_validate(saved)
    old.calculate_totals()
    assert old.api_usage == {}


def test_missing_usage_and_network_failure():
    class Stub:
        def request(self, method, url, **kwargs):
            if url == "fail":
                raise TimeoutError("secret")
            return HttpResponse(200, {"usage": {"cost": 0, "prompt_tokens": 15}})

    rows = []
    t = TrialTransport(Stub(), rows, "openrouter")
    with pytest.raises(TimeoutError):
        t.request("POST", "fail", json={})
    t.request("POST", "ok", json={})
    assert "secret" not in str(rows)
    assert rows[0]["session_id"] == rows[1]["session_id"]
    summary = summarize_requests(rows)["code"]
    assert (
        summary["requests"] == 2 and summary["cost_known"] == 1 and summary["known_cost_usd"] == 0
    )
    assert summary["cache_known"] == 0 and summary["tokens_fresh"] is None
    assert summary["tokens_cache_write"] is None


def test_other_channels_unchanged():
    adapter = OpenAICompatAdapter("https://example.test", transport=Wire())
    client = trial_adapter(adapter, "openai_compat", [])
    client.chat("model", [])
    assert "session_id" not in adapter.transport.bodies[0]


def test_display_partial_coverage():
    from harness.cli.progress.usage import usage_lines

    rows = [
        dict(stage="metadata", tokens_input=10, tokens_cached=6, tokens_fresh=4, cost_usd=0),
        dict(stage="metadata"),
        dict(stage="code"),
    ]
    text = "\n".join(usage_lines(summarize_requests(rows), "openrouter", 85))
    assert "кэш 60.0% (1/2)" in text and "новые 4 · из кэша 6" in text
    assert "цена ≈ 0.0000 ₽ (1/2)" in text and "цена — (0/1)" in text


def test_retry_after_resume_keeps_trial_history():
    adapter = OpenAICompatAdapter("https://example.test", transport=Wire())
    rows = [{"stage": "code", "session_id": "previous", "cost_usd": 0.02}]
    client = trial_adapter(adapter, "openrouter", rows)
    client.chat("model", [])
    assert adapter.transport.bodies[0]["session_id"] == "previous"
    assert summarize_requests(rows)["code"]["known_cost_usd"] == pytest.approx(0.03)


@pytest.mark.parametrize("failure,expected", [("empty", 660), ("http", 550)])
def test_resume_keeps_unresolved_cost_and_starts_only_the_next_task(tmp_path, failure, expected):
    from harness.generate.usage.pricing import PriceTable

    class Interrupted(Wire):
        def request(self, *args, **kwargs):
            response = super().request(*args, **kwargs)
            if len(self.bodies) == 3:
                if failure == "http":
                    return HttpResponse(503, {"error": "unavailable"})
                response.body["choices"][0]["message"]["content"] = " "
            return response

    wire = Interrupted()
    runner = GenerationRunner(
        adapter_factory=lambda *_: OpenAICompatAdapter("https://example.test", transport=wire),
        results_dir=tmp_path,
        concurrency=1,
        retries=0,
        max_cost=0.0002,
    )
    key = "gemini38_or"
    runner.pricing = PriceTable(prices={runner.models[key].id: {"input": 1, "output": 1}})
    args = dict(
        category="B",
        model_keys=[key],
        task_ids=["P1-1-001", "P1-1-002"],
        release="prism-1.1-1226",
        runs=1,
    )
    first = runner.run_experiment(**args)
    assert not first.task_results[0].runs[0].success and len(wire.bodies) == 3
    assert first.total_tokens == expected - 330
    args["resume"] = first.experiment_name
    blocked = runner.run_experiment(**args)
    assert blocked.total_tokens == first.total_tokens and len(wire.bodies) == 3
    runner.max_cost = 0.00054
    resumed = runner.run_experiment(**args)
    assert len(wire.bodies) == 6
    unresolved, completed = resumed.task_results
    assert unresolved.task_id == "P1-1-001" and completed.task_id == "P1-1-002"
    assert unresolved.runs == first.task_results[0].runs
    assert unresolved.runs[0].outcome == "unresolved"
    assert completed.runs[0].completed
    assert [item["task"] for item in resumed.audit["missing"]] == ["P1-1-001"]
    for pair in (unresolved, completed):
        assert len(pair.runs[0].api_requests) == 3
        assert pair.runs[0].context_tokens_input == 200
    assert resumed.total_tokens == expected
    assert resumed.total_cost == pytest.approx(expected / 1e6)
    repeated = runner.run_experiment(**args)
    assert len(wire.bodies) == 6 and repeated.total_cost == resumed.total_cost
    assert repeated.total_tokens == resumed.total_tokens


def test_aitunnel_and_openrouter_together(tmp_path):
    from harness.cli.progress.usage import usage_lines

    def response_body(**usage):
        return dict(choices=[dict(message=dict(content="BSL"))], usage=usage)

    class Gateway:
        def request(self, method, url, *, json, **kwargs):
            if "openrouter" in url:
                assert json["session_id"]
                return HttpResponse(200, response_body(cost=0.01))
            assert "session_id" not in json
            return HttpResponse(
                200,
                response_body(
                    cost_rub="0.125",
                    prompt_tokens=200,
                    completion_tokens=30,
                    prompt_tokens_details=dict(cached_tokens=150, cache_write_tokens=10),
                ),
            )

    runner = GenerationRunner(
        results_dir=tmp_path,
        adapter_factory=lambda k, e: OpenAICompatAdapter(
            e.access.endpoint or "https://openrouter.ai/api/v1", transport=Gateway()
        ),
    )
    exp = runner.run_experiment(
        "A", ["gemini", "gemini38_or"], ["A1"], release="prism-1.0-0626", runs=1
    )
    assert set(exp.api_usage) == {"aitunnel", "openrouter"}
    assert exp.rub_per_usd == 85
    a = exp.api_usage["aitunnel"]["code"]
    assert a["known_cost_rub"] == 0.125 and a["known_cost_usd"] is None
    assert (a["tokens_cached"], a["tokens_fresh"], a["tokens_cache_write"]) == (150, 50, 10)
    text = " ".join(
        line for k, v in exp.api_usage.items() for line in usage_lines(v, k, exp.rub_per_usd)
    )
    assert "0.8500 ₽" in text and "0.125000 ₽" in text and "$" not in text
    data = json.loads((tmp_path / (exp.experiment_name + ".json")).read_text())
    assert data["api_usage"] == exp.api_usage
    assert all(t["runs"][0]["api_requests"] for t in data["task_results"])
