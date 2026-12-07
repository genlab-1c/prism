"""Адаптер Yandex Cloud Foundation Models (YandexGPT, Alice и др. serverless-модели).

Формат запроса/ответа НЕ совпадает с OpenAI, поэтому переводим вручную:
 - запрос: {modelUri, completionOptions, messages:[{role, text}], tools?};
 - ответ:  {result:{alternatives:[{message:{role, text | toolCallList}}], usage}}.
modelUri собирается из folder_id и id модели: gpt://<folder>/<model_id> (например
yandexgpt/latest). Seed не поддерживается. Function calling — в нативном формате Yandex
(toolCallList / toolResultList; arguments — ОБЪЕКТ, не строка). Авторизация — Api-Key
(или IAM-токен).
"""

from __future__ import annotations

import json

from ..types import ChatMessage, LLMResult, ToolCall
from ..usage.tokens import parse_tokens
from .yandex import YandexAdapter

_BASE_URL = "https://llm.api.cloud.yandex.net"


def _to_yandex_message(m: ChatMessage) -> dict:
    """ChatMessage → сообщение Yandex: текст {role, text} либо нативные
    toolCallList (вызовы модели) / toolResultList (результаты инструментов)."""
    if m.tool_calls:
        return {
            "role": "assistant",
            "toolCallList": {
                "toolCalls": [
                    {"functionCall": {"name": tc.name, "arguments": tc.arguments}}
                    for tc in m.tool_calls
                ]
            },
        }
    if m.role == "tool":
        return {
            "role": "assistant",
            "toolResultList": {
                "toolResults": [{"functionResult": {"name": m.name or "", "content": m.content}}]
            },
        }
    return {"role": m.role, "text": m.content}


def _to_toolcall(tc: dict) -> ToolCall:
    """toolCalls[].functionCall (name + arguments-объект) → нормализованный ToolCall."""
    fc = tc.get("functionCall", {}) or {}
    return ToolCall(
        function={
            "name": fc.get("name", ""),
            "arguments": json.dumps(fc.get("arguments", {}), ensure_ascii=False),
        }
    )


class YandexGPTAdapter(YandexAdapter):
    name = "yandexgpt"
    supports_seed = False
    supports_tools = True  # function calling (нативный формат Yandex)

    def __init__(
        self,
        api_key: str,
        folder_id: str,
        base_url: str = _BASE_URL,
        iam: bool = False,
        transport=None,
        timeout: int = 120,
    ):
        super().__init__(api_key, folder_id, base_url, iam, transport, timeout)

    def chat(
        self,
        model_id,
        messages,
        *,
        temperature=0.0,
        max_tokens=4096,
        seed=None,
        tools=None,
        tool_choice="auto",
    ) -> LLMResult:
        headers = self._headers("x-folder-id")
        body: dict = {
            "modelUri": self._model_uri(model_id),
            "completionOptions": {"temperature": temperature, "maxTokens": str(max_tokens)},
            "messages": [_to_yandex_message(m) for m in messages],
        }
        if tools:  # OpenAI-формат tools → формат Yandex
            body["tools"] = [{"function": t["function"]} for t in tools]
            # tool_choice не шлём: Yandex по умолчанию auto, а строкой он ломает запрос
        return self._post_chat(
            f"{self.base_url}/foundationModels/v1/completion", headers, body, model_id, self._parse
        )

    @staticmethod
    def _parse(body: dict | None, model_id: str, elapsed: float) -> LLMResult:
        result = (body or {}).get("result", {}) or {}
        alts = result.get("alternatives", []) or []
        content, tool_calls = "", None
        if alts:
            msg = alts[0].get("message", {}) or {}
            content = msg.get("text", "") or ""
            raw_tc = (msg.get("toolCallList", {}) or {}).get("toolCalls") or []
            if raw_tc:
                tool_calls = [_to_toolcall(tc) for tc in raw_tc]
        return LLMResult(
            success=True,
            content=content,
            tool_calls=tool_calls,
            **parse_tokens(result.get("usage")).result_fields(),
            elapsed=elapsed,
            model_used=result.get("modelVersion", model_id),
            raw=body,
        )
