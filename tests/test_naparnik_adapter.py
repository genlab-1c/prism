"""Офлайн-тесты адаптера публичного API «1С:Напарник» — без сети и ключа."""

from __future__ import annotations

import json

from harness.generate.adapters import NaparnikAdapter, build_adapter
from harness.generate.adapters.transport import HttpResponse
from harness.generate.types import ChatMessage
from harness.generate.usage.requests import trial_adapter


class FakeTransport:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def request(self, method, url, *, headers, json=None, data=None, timeout=120):
        self.calls.append(
            {
                "method": method,
                "url": url,
                "headers": headers,
                "json": json,
                "data": data,
                "timeout": timeout,
            }
        )
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def ok(body):
    return HttpResponse(200, body, json.dumps(body, ensure_ascii=False))


def sse(*packets):
    text = "".join(f"data: {json.dumps(p, ensure_ascii=False)}\r\n\r\n" for p in packets)
    return HttpResponse(200, None, text)


def assistant(uuid, content, *, tools=None):
    payload = {"content": content, "reasoning_content": None}
    if tools:
        payload["tool_calls"] = tools
    return {"uuid": uuid, "role": "assistant", "content": payload, "finished": True}


MSGS = [ChatMessage.system("Только BSL"), ChatMessage.user("Напиши функцию")]
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_object_structure",
            "description": "Структура объекта",
            "parameters": {"type": "object", "properties": {"name": {"type": "string"}}},
        },
    }
]


def test_single_shot_creates_conversation_and_parses_final_sse():
    transport = FakeTransport(
        [
            ok({"uuid": "conv-1"}),
            sse(
                {"uuid": "user-1", "role": "user", "finished": True},
                {
                    "uuid": "a1",
                    "role": "assistant",
                    "content_delta": {"content": "Функция"},
                    "finished": False,
                },
                assistant("a1", "Функция Тест() КонецФункции"),
            ),
        ]
    )
    adapter = NaparnikAdapter("secret", transport=transport)
    result = adapter.chat("1c-naparnik-public-api", MSGS, temperature=0.1, max_tokens=123)

    assert result.success
    assert result.content == "Функция Тест() КонецФункции"
    assert result.system_fingerprint == "public_api"
    assert transport.calls[0]["url"].endswith("/public/v1/conversations")
    assert transport.calls[0]["headers"]["Authorization"] == "Bearer secret"
    request = transport.calls[1]["json"]
    assert request["content"] == "Только BSL\n\nНапиши функцию"
    assert request["parent_uuid"] is None
    assert "temperature" not in request and "max_tokens" not in request
    assert transport.calls[1]["headers"]["Accept"] == "text/event-stream"


def test_tool_results_continue_same_conversation():
    call = {
        "id": "call-1",
        "function": {"name": "get_object_structure", "arguments": '{"name":"Справочник.Товары"}'},
    }
    transport = FakeTransport(
        [
            ok({"uuid": "conv-1"}),
            sse(assistant("assistant-1", "", tools=[call])),
            sse(
                {"uuid": "tool-1", "role": "tool", "finished": True},
                assistant("assistant-2", "Функция Готово() КонецФункции"),
            ),
        ]
    )
    adapter = NaparnikAdapter("secret", transport=transport)
    rows = []
    adapter = trial_adapter(adapter, "naparnik", rows)
    first = adapter.chat("1c-naparnik-public-api", MSGS, tools=TOOLS)
    assert first.tool_calls and first.tool_calls[0].name == "get_object_structure"

    continued = MSGS + [
        ChatMessage.assistant("", tool_calls=first.tool_calls),
        ChatMessage.tool_response(
            "Справочник Товары: реквизит Код",
            tool_call_id="call-1",
            name="get_object_structure",
        ),
    ]
    second = adapter.chat("1c-naparnik-public-api", continued, tools=TOOLS)

    assert second.success and second.content.startswith("Функция")
    assert [row["stage"] for row in rows] == ["metadata", "metadata"]
    assert all(row["temperature"] is None and row["max_tokens"] is None for row in rows)
    assert len(transport.calls) == 3  # создание + user + tool, повторного создания нет
    assert transport.calls[1]["json"]["tools"] == [TOOLS[0]["function"]]
    tool_request = transport.calls[2]["json"]
    assert tool_request["role"] == "tool"
    assert tool_request["parent_uuid"] == "assistant-1"
    assert tool_request["content"] == [
        {
            "content": "Справочник Товары: реквизит Код",
            "tool_call_id": "call-1",
            "status": "ok",
        }
    ]
    assert transport.calls[2]["url"].endswith("/conversations/conv-1/messages")


def test_repeated_single_shot_uses_new_conversation():
    transport = FakeTransport(
        [
            ok({"uuid": "conv-1"}),
            sse(assistant("a1", "Первый")),
            ok({"uuid": "conv-2"}),
            sse(assistant("a2", "Второй")),
        ]
    )
    adapter = NaparnikAdapter("secret", transport=transport)
    assert adapter.chat("m", MSGS).content == "Первый"
    assert adapter.chat("m", MSGS).content == "Второй"
    assert len(transport.calls) == 4
    assert transport.calls[2]["url"].endswith("/public/v1/conversations")


def test_sse_error_and_http_error_are_failures():
    transport = FakeTransport(
        [
            ok({"uuid": "conv-1"}),
            sse({"error": "limit", "error_type": "budget_exceeded"}),
            HttpResponse(401, {"error": "bad key", "error_type": "invalid_token"}, ""),
        ]
    )
    adapter = NaparnikAdapter("secret", transport=transport)
    result = adapter.chat("m", MSGS)
    assert not result.success and "budget_exceeded" in result.error

    # После ошибки ретрай не продолжает полусформированный диалог, а создаёт новый.
    retry = adapter.chat("m", MSGS)
    assert not retry.success and "401" in retry.error


def test_syntax_checker_is_accepted_until_final_code():
    call = {
        "id": "validate-1",
        "function": {
            "name": "mcp__syntax-checker__validate",
            "arguments": '{"code":"Функция Тест() КонецФункции"}',
        },
    }
    transport = FakeTransport(
        [
            ok({"uuid": "conv-1"}),
            sse(assistant("assistant-1", "", tools=[call])),
            sse(assistant("assistant-2", "Функция Тест() КонецФункции")),
        ]
    )
    adapter = NaparnikAdapter("secret", transport=transport)
    result = adapter.chat("m", MSGS)

    assert result.success and result.content == "Функция Тест() КонецФункции"
    approval = transport.calls[2]["json"]
    assert approval["parent_uuid"] == "assistant-1"
    assert approval["content"] == [
        {"content": None, "tool_call_id": "validate-1", "status": "accepted"}
    ]


def test_other_server_tools_are_rejected():
    call = {
        "id": "execute-1",
        "function": {"name": "mcp__runner__execute", "arguments": "{}"},
    }
    transport = FakeTransport(
        [
            ok({"uuid": "conv-1"}),
            sse(assistant("assistant-1", "", tools=[call])),
            sse(assistant("assistant-2", "Функция БезЗапуска() КонецФункции")),
        ]
    )
    adapter = NaparnikAdapter("secret", transport=transport)
    result = adapter.chat("m", MSGS)

    assert result.success and result.content.startswith("Функция")
    rejection = transport.calls[2]["json"]["content"][0]
    assert rejection["status"] == "rejected"
    assert "не разрешён" in rejection["content"]


def test_budget_and_registry():
    transport = FakeTransport([ok({"limits": {"weekly": {"used_percent": 18.0}}})])
    adapter = NaparnikAdapter("secret", transport=transport)
    assert adapter.budget()["limits"]["weekly"]["used_percent"] == 18.0

    registered = build_adapter(
        "naparnik",
        endpoint="https://code.1c.ai",
        env={"ONEC_NAPARNIK_API_KEY": "key"},
        transport=FakeTransport([]),
    )
    assert isinstance(registered, NaparnikAdapter)
    assert registered.supports_tools and not registered.supports_seed
