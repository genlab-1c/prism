"""Публичный API «1С:Напарник разработчика» (бета).

API не OpenAI-совместимый: сначала создаётся серверный диалог, затем сообщения
возвращаются потоком SSE. Один Adapter может обслужить несколько независимых
диалогов; продолжение с tool-ответами идёт в исходном диалоге, а повторный
single-shot с тем же промптом создаёт новый.

Документация: https://code.1c.ai/public-api/
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field

from ..types import ChatMessage, LLMResult, ToolCall
from .base import Adapter, http_error


@dataclass
class _Conversation:
    uuid: str
    parent_uuid: str | None = None
    history: list[ChatMessage] = field(default_factory=list)


class NaparnikAdapter(Adapter):
    name = "naparnik"
    supports_seed = False
    supports_tools = True

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://code.1c.ai",
        transport=None,
        timeout: int = 300,
    ):
        super().__init__(transport, timeout)
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self._conversations: dict[str, _Conversation] = {}

    def budget(self) -> dict:
        """Текущее состояние квот API; абсолютные значения сервис не публикует."""
        resp, _, err = self._send(
            "GET", f"{self.base_url}/public/v1/budget", headers=self._headers()
        )
        if err:
            raise RuntimeError(f"{self.name}: {err}")
        if resp.status_code != 200:
            raise RuntimeError(http_error(resp))
        return resp.body or {}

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
        # temperature/max_tokens/seed/tool_choice в публичном контракте отсутствуют:
        # намеренно не отправляем их и не объявляем поддержку этих ручек.
        started = time.monotonic()
        key = self._conversation_key(messages, tools)
        conversation = self._conversations.get(key)
        is_continuation = conversation is not None and self._is_continuation(conversation, messages)

        if conversation is not None and not is_continuation:
            # Одинаковый single-shot — независимый прогон в новом диалоге.
            # Изменённая история также не должна молча попасть в прежний диалог.
            conversation = None

        if conversation is None:
            content = self._initial_content(messages)
            if not content:
                return LLMResult.failure(f"{self.name}: нет пользовательского сообщения")
            conversation, error = self._create_conversation(model_id)
            if error:
                return LLMResult.failure(error, time.monotonic() - started)
            body = {
                "parent_uuid": None,
                "role": "user",
                "content": content,
                "no_generate": False,
            }
            if tools:
                body["tools"] = self._client_tools(tools)
        else:
            new_messages = messages[len(conversation.history) :]
            # Локальная история PRISM включает assistant с tool_calls, но на сервере этот
            # ход уже есть. Отправляем только новые результаты инструментов.
            tool_messages = [m for m in new_messages if m.role == "tool"]
            if not tool_messages or any(m.role not in ("assistant", "tool") for m in new_messages):
                self._conversations.pop(key, None)
                return LLMResult.failure(
                    f"{self.name}: продолжение диалога должно содержать только tool-ответы",
                    time.monotonic() - started,
                )
            body = {
                "parent_uuid": conversation.parent_uuid,
                "role": "tool",
                "content": [
                    {
                        "content": m.content,
                        "tool_call_id": m.tool_call_id or "",
                        "status": "ok",
                    }
                    for m in tool_messages
                ],
                "no_generate": False,
            }

        headers = self._headers()
        headers["Accept"] = "text/event-stream"
        server_steps = 0
        while True:
            resp, _, err = self._send(
                "POST",
                f"{self.base_url}/public/v1/conversations/{conversation.uuid}/messages",
                headers=headers,
                json=body,
            )
            if err or resp.status_code != 200:
                self._conversations.pop(key, None)  # ретрай начнёт чистый диалог
                error = f"{self.name}: {err}" if err else http_error(resp)
                return LLMResult.failure(error, time.monotonic() - started)

            result, parent_uuid = self._parse_sse(resp.text, model_id, conversation.uuid)
            result.elapsed = time.monotonic() - started
            if not result.success:
                self._conversations.pop(key, None)
                return result

            conversation.parent_uuid = parent_uuid or conversation.parent_uuid
            calls = result.tool_calls or []
            server_calls = [call for call in calls if call.name.startswith("mcp__")]
            if not server_calls or len(server_calls) != len(calls):
                break  # обычный текст или клиентские инструменты PRISM → возвращаем оркестратору

            # Встроенная проверка BSL безопасна и нужна агенту для завершения ответа.
            # Все прочие серверные действия запрещены условиями бенчмарка.
            if server_steps >= 4:
                self._conversations.pop(key, None)
                return LLMResult.failure(
                    f"{self.name}: превышен предел серверных инструментов в одном ответе",
                    time.monotonic() - started,
                )
            allowed = all(call.name.startswith("mcp__syntax-checker__") for call in server_calls)
            body = {
                "parent_uuid": conversation.parent_uuid,
                "role": "tool",
                "content": [
                    {
                        "content": (
                            None
                            if allowed
                            else f"Инструмент {call.name} не разрешён условиями PRISM"
                        ),
                        "tool_call_id": call.id,
                        "status": "accepted" if allowed else "rejected",
                    }
                    for call in server_calls
                ],
                "no_generate": False,
            }
            server_steps += 1

        conversation.history = list(messages)
        self._conversations[key] = conversation
        return result

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    def _create_conversation(self, model_id: str) -> tuple[_Conversation | None, str | None]:
        resp, _, err = self._send(
            "POST",
            f"{self.base_url}/public/v1/conversations",
            headers=self._headers(),
            json={
                "ui_language": "ru",
                "programming_language": "1c",
                "script_language": "ru",
                "title": f"PRISM · {model_id}",
            },
        )
        if err:
            return None, f"{self.name}: {err}"
        if resp.status_code != 200:
            return None, http_error(resp)
        uuid = (resp.body or {}).get("uuid")
        if not uuid:
            return None, f"{self.name}: создание диалога не вернуло uuid"
        return _Conversation(uuid=uuid), None

    @staticmethod
    def _initial_content(messages: list[ChatMessage]) -> str:
        """System-инструкции PRISM склеиваем с первым user: роли system в API нет."""
        parts: list[str] = []
        for message in messages:
            if message.role == "system":
                if message.content:
                    parts.append(message.content)
            elif message.role == "user":
                if message.content:
                    parts.append(message.content)
                break
            else:
                break
        return "\n\n".join(parts)

    @classmethod
    def _conversation_key(cls, messages: list[ChatMessage], tools: list[dict] | None) -> str:
        raw = json.dumps(
            [cls._initial_content(messages), tools or []],
            ensure_ascii=False,
            sort_keys=True,
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    @staticmethod
    def _history(messages: list[ChatMessage]) -> list[dict]:
        return [m.model_dump(mode="json") for m in messages]

    @classmethod
    def _is_continuation(cls, conversation: _Conversation, messages: list[ChatMessage]) -> bool:
        old = conversation.history
        return len(messages) > len(old) and cls._history(old) == cls._history(messages[: len(old)])

    @staticmethod
    def _client_tools(tools: list[dict]) -> list[dict]:
        """OpenAI function-формат PRISM → ClientTool публичного API."""
        converted = []
        for tool in tools:
            function = tool.get("function", tool)
            converted.append(
                {
                    "name": function.get("name", ""),
                    "description": function.get("description", ""),
                    "parameters": function.get("parameters", {"type": "object", "properties": {}}),
                }
            )
        return converted

    @staticmethod
    def _packets(text: str) -> list[dict]:
        """SSE data-события → JSON-пакеты; комментарии и [DONE] игнорируются."""
        packets = []
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if not data or data == "[DONE]":
                continue
            try:
                packet = json.loads(data)
            except json.JSONDecodeError:
                continue
            if isinstance(packet, dict):
                packets.append(packet)
        return packets

    def _parse_sse(
        self, text: str, model_id: str, conversation_uuid: str
    ) -> tuple[LLMResult, str | None]:
        packets = self._packets(text)
        raw = {"conversation_uuid": conversation_uuid, "packets": packets}
        for packet in packets:
            if packet.get("error"):
                return LLMResult(
                    success=False,
                    error=f"{self.name}: {packet['error']} ({packet.get('error_type', 'sse')})",
                    raw=raw,
                ), None

        finals = [
            p
            for p in packets
            if p.get("role") == "assistant" and p.get("finished") and p.get("content")
        ]
        if not finals:
            return LLMResult(
                success=False,
                error=f"{self.name}: SSE завершился без финального assistant-пакета",
                raw=raw,
            ), None

        # В потоке могут быть служебные инструменты и несколько assistant-сообщений.
        # Финальный пакет приоритетнее накопленных deltas по контракту API.
        final = finals[-1]
        content = final["content"]
        if isinstance(content, str):
            content = {"content": content}
        tool_calls = []
        for item in content.get("tool_calls", []) or []:
            function = item.get("function", {}) or {}
            arguments = function.get("arguments", "{}")
            if isinstance(arguments, dict | list):
                arguments = json.dumps(arguments, ensure_ascii=False)
            tool_calls.append(
                ToolCall(
                    id=item.get("id", ""),
                    function={"name": function.get("name", ""), "arguments": arguments or "{}"},
                )
            )
        return LLMResult(
            success=True,
            content=content.get("content") or "",
            tool_calls=tool_calls or None,
            reasoning=content.get("reasoning_content") or "",
            finish_reason="stop",
            system_fingerprint="public_api",
            model_used=model_id,
            raw=raw,
        ), final.get("uuid")
