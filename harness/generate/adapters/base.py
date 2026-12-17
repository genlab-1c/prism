"""Базовый контракт адаптера LLM.

Адаптер ничего не знает о бенчмарке (детерминизм, хеши, прогоны — слоем выше);
его дело — вызвать API провайдера и привести ответ к LLMResult. Возможности
(seed/tools) объявляются классом честно: оркестратор по ним решает, что слать.
"""

from __future__ import annotations

import math
import os
import threading
import time
from abc import ABC, abstractmethod

from ..types import ChatMessage, LLMResult
from ..usage.tokens import parse_tokens
from .transport import HttpResponse, Transport, default_transport

_SEND_PACE_LOCK = threading.Lock()
_NEXT_SEND_AT = 0.0


def rate_limited_before_generation(response: HttpResponse) -> bool:
    if response.status_code != 429:
        return False
    data = response.body if isinstance(response.body, dict) else {}
    nested = data.get("result")
    return not any(
        part.get(k)
        for part in (data, nested)
        if isinstance(part, dict)
        for k in ("usage", "choices", "output", "alternatives")
    )


def http_error(resp: HttpResponse) -> str:
    """Человекочитаемая ошибка из не-200 ответа (разные провайдеры — разные поля)."""
    msg = f"HTTP {resp.status_code}"
    body = resp.body
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            return f"{msg}: {err.get('message', err)}"
        if err:
            return f"{msg}: {err}"
        if body.get("message"):
            return f"{msg}: {body['message']}"
    return f"{msg}: {(resp.text or '')[:200]}"


class Adapter(ABC):
    """Единый контракт: chat(model_id, messages, ...) -> LLMResult."""

    name: str = "adapter"
    supports_seed: bool = False
    supports_tools: bool = False

    def __init__(self, transport: Transport | None = None, timeout: int = 120):
        self.transport = transport or default_transport
        self.timeout = timeout

    @abstractmethod
    def chat(
        self,
        model_id: str,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.0,
        max_tokens: int = 4096,
        seed: int | None = None,
        tools: list[dict] | None = None,
        tool_choice: str = "auto",
    ) -> LLMResult:
        """Один вызов генерации. Неподдерживаемые параметры адаптер молча игнорирует."""
        ...

    # ── общая обвязка: таймер + ловля сетевых ошибок ─────────────────────────
    def _send(
        self,
        method: str,
        url: str,
        *,
        headers: dict,
        json: dict | None = None,
        data: dict | None = None,
    ) -> tuple[HttpResponse | None, float, str | None]:
        """(ответ|None, прошло_сек, ошибка|None). Исключение транспорта → ошибка, не падение."""
        # Опциональная частота запросов на процесс: один лимит на все потоки и этапы
        # (поиск метаданных и генерация). Нужна для аккаунтов с низким RPM.
        global _NEXT_SEND_AT
        try:
            interval = max(0.0, float(os.environ.get("PRISM_API_MIN_INTERVAL", "0")))
        except ValueError:
            interval = 0.0
        if interval and math.isfinite(interval):
            with _SEND_PACE_LOCK:
                now = time.monotonic()
                wait = max(0.0, _NEXT_SEND_AT - now)
                _NEXT_SEND_AT = max(now, _NEXT_SEND_AT) + interval
            if wait:
                time.sleep(wait)
        start = time.monotonic()
        try:
            resp = self.transport.request(
                method, url, headers=headers, json=json, data=data, timeout=self.timeout
            )
            return resp, time.monotonic() - start, None
        except Exception as e:  # noqa: BLE001 — сеть: возвращаем как failure
            return None, time.monotonic() - start, str(e) or type(e).__name__

    def _post_chat(self, url, headers, body, model_id, parse) -> LLMResult:
        """Транспорт и ошибки общие, преобразование ответа задаёт провайдер."""
        resp, elapsed, err = self._send("POST", url, headers=headers, json=body)
        if err:
            return LLMResult.failure(f"{self.name}: {err}", elapsed)

        def failed(message):
            # Даже HTTP-ошибка может содержать оплаченный расход.
            data = resp.body if isinstance(resp.body, dict) else {}
            nested = data.get("result")
            if self.name == "yandexgpt" and isinstance(nested, dict):
                data = nested
            usage = parse_tokens(data.get("usage"))
            fields = usage.result_fields()
            # Оплаченный ответ или частичная генерация не дают права на новый запрос.
            if rate_limited_before_generation(resp):
                fields["rate_limited_before_generation"] = True
            return LLMResult.failure(message, elapsed).model_copy(update=fields)

        if resp.status_code != 200:
            return failed(http_error(resp))
        if not isinstance(resp.body, dict):
            return LLMResult.failure(f"{self.name}: ожидался JSON-объект", elapsed)
        try:
            return parse(resp.body, model_id, elapsed)
        except (AttributeError, IndexError, KeyError, TypeError, ValueError) as exc:
            # Ответ может содержать промпт и код. В диагностику попадает только тип ошибки.
            return failed(f"{self.name}: неверный формат ответа ({type(exc).__name__})")
