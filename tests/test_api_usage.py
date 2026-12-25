import pytest

from harness.generate.adapters.gigachat import GigaChatAdapter
from harness.generate.adapters.openai_compat import OpenAICompatAdapter
from harness.generate.adapters.transport import HttpResponse
from harness.generate.adapters.yandex_responses import YandexResponsesAdapter
from harness.generate.adapters.yandexgpt import YandexGPTAdapter
from harness.generate.runner.results import ExperimentResult, RunResult, TaskResult
from harness.generate.types import ChatMessage
from harness.generate.usage.requests import (
    response_usage,
    summarize_channels,
    trial_adapter,
)


class Wire:
    def __init__(self, body):
        self.body = body
        self.auth = 0

    def request(self, method, url, *, json=None, **kwargs):
        if json is None:
            self.auth += 1
            return HttpResponse(200, {"access_token": "private", "expires_at": 9999999999999})
        assert "session_id" not in json
        return HttpResponse(200, self.body)


def chat_body(**usage):
    return dict(choices=[dict(message=dict(content="BSL"))], usage=usage)


@pytest.mark.parametrize("channel", ["yandexgpt", "yandex_responses", "gigachat", "openai_compat"])
def test_adapter_usage_and_auth(channel):
    usage = dict(prompt_tokens=20, completion_tokens=4, cost=0.7)
    if channel == "gigachat":
        wire = Wire(chat_body(**usage))
        adapter = GigaChatAdapter("key", transport=wire)
    elif channel == "openai_compat":
        wire = Wire(chat_body(**usage))
        adapter = OpenAICompatAdapter("https://example.test", transport=wire)
    elif channel == "yandexgpt":
        wire = Wire(
            dict(
                result=dict(
                    usage=dict(
                        inputTextTokens="20",
                        completionTokens="4",
                        completionTokensDetails=dict(reasoningTokens="3"),
                    ),
                    alternatives=[dict(message=dict(text="BSL"))],
                )
            )
        )
        adapter = YandexGPTAdapter("key", "folder", transport=wire)
    else:
        wire = Wire(
            dict(
                output=[dict(type="message", content=[dict(type="output_text", text="BSL")])],
                usage=dict(
                    input_tokens=20,
                    output_tokens=4,
                    input_tokens_details=dict(cached_tokens=8),
                    output_tokens_details=dict(reasoning_tokens=3),
                ),
            )
        )
        adapter = YandexResponsesAdapter("key", "folder", transport=wire)
    rows = []
    for tools in [
        [
            {
                "type": "function",
                "function": {"name": "lookup", "parameters": {"type": "object", "properties": {}}},
            }
        ],
        None,
    ]:
        adapter = trial_adapter(adapter, channel, rows)
        result = adapter.chat("model", [ChatMessage.user("private")], tools=tools)
        assert result.tokens_total == 24
        assert result.tokens_reasoning == (rows[-1]["reasoning_tokens"] or 0)
        assert result.tokens_cached == (rows[-1]["tokens_cached"] or 0)
    assert wire.auth == int(channel == "gigachat")
    assert [r["stage"] for r in rows] == ["metadata", "code"]
    assert all((r["tokens_input"], r["tokens_output"]) == (20, 4) for r in rows)
    assert rows[0]["tokens_cached"] == (8 if channel == "yandex_responses" else None)
    if channel.startswith("yandex"):
        assert rows[0]["reasoning_tokens"] == 3
    assert rows[0]["session_id"] is None and rows[0]["provider"] is None
    assert rows[0]["cost_usd"] is None and rows[0]["cost_rub"] is None
    assert all(row["requested_model"] == "model" and row["reported_model"] is None for row in rows)
    assert all(row["max_tokens"] == 4096 and row["temperature"] == 0 for row in rows)
    assert "folder" not in str(rows)
    assert "private" not in str(rows)


def test_legacy_and_missing_values():
    old = RunResult.model_validate(
        dict(run_index=0, openrouter_requests=[{"stage": "code", "cost_usd": 0.5}])
    )
    assert summarize_channels(old.api_requests)["openrouter"]["code"]["known_cost_usd"] == 0.5
    exp = ExperimentResult.model_validate(
        dict(
            experiment_name="test",
            category="A",
            timestamp="",
            openrouter_usage={"code": {"requests": 1}},
        )
    )
    assert exp.api_usage["openrouter"]["code"]["requests"] == 1
    row = response_usage(HttpResponse(429, {"error": {"message": "private"}}), "aitunnel")
    assert row["status"] == 429 and row["cost_rub"] is None and row["tokens_input"] is None
    exp.calculate_totals()
    assert exp.api_usage["openrouter"]["code"]["requests"] == 1


def test_partial_charges():
    rows = [{"stage": "code", "cost_usd": amount} for amount in (0.01, None, 0)]
    summary = summarize_channels(rows)["openrouter"]
    assert summary["code"]["cost_known"] == 2
    assert summary["code"]["known_cost_usd"] == 0.01


def test_independent_journals_for_reused_adapter():
    class Gateway:
        def request(self, method, url, *, json, **kwargs):
            return HttpResponse(200, chat_body(cost=0.01))

    a, b = [], []
    original = OpenAICompatAdapter("https://example.test", transport=Gateway())
    first = trial_adapter(original, "openrouter", a)
    second = trial_adapter(first, "openrouter", b)
    second.chat("m", [])
    first.chat("m", [])
    assert len(a) == len(b) == 1
    assert a[0]["session_id"] != b[0]["session_id"]


def test_two_currencies_roundtrip_and_resume():
    tasks = []
    for channel, usage in (
        ("openrouter", {"cost": 0.01}),
        ("aitunnel", {"cost_rub": "0.125", "cost": 2}),
    ):
        pair = TaskResult(task_id="t", task_name="t", model_id=channel, model_name=channel)
        row = dict(
            stage="metadata",
            channel=channel,
            session_id="s",
            **response_usage(HttpResponse(200, chat_body(**usage)), channel),
        )
        pair.record_run(
            RunResult(
                run_index=0,
                success=False,
                context_tokens_input=10,
                context_cost=0.02,
                api_requests=[row],
            )
        )
        pair = TaskResult.model_validate_json(pair.model_dump_json())
        assert pair.runs[0].session_id == "s"
        pair.record_run(
            RunResult(
                run_index=0,
                response="BSL",
                tokens_total=30,
                cost_total=0.03,
                context_tokens_total=5,
                context_cost=0.01,
                api_requests=[dict(stage="code", channel=channel)],
            )
        )
        assert pair.total_tokens == 45 and pair.total_cost == pytest.approx(0.06)
        assert len(pair.runs[0].api_requests) == 2
        with pytest.raises(ValueError, match="завершена"):
            pair.record_run(pair.runs[0])
        tasks.append(pair)
    exp = ExperimentResult(experiment_name="test", category="B", timestamp="", task_results=tasks)
    exp.calculate_totals()
    saved = ExperimentResult.model_validate_json(exp.model_dump_json())
    saved.calculate_totals()
    assert saved.api_usage == exp.api_usage
    assert saved.total_tokens == 90 and saved.total_cost == pytest.approx(0.12)
    assert saved.api_usage["aitunnel"]["metadata"]["known_cost_rub"] == 0.125
    assert saved.api_usage["aitunnel"]["metadata"]["known_cost_usd"] is None
    assert saved.api_usage["openrouter"]["metadata"]["known_cost_usd"] == 0.01
    assert saved.api_usage["openrouter"]["code"]["cost_known"] == 0
