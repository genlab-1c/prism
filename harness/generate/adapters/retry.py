"""Повтор вызова модели при транзиентном сбое сети.

Адаптер ловит сетевое исключение в LLMResult(success=False, error=...) и не падает;
здесь — решение «повторять или нет» по тексту ошибки (адаптер остаётся «глупым»,
статус-код уже зашит в error строкой http_error).

Для ADR-0006 автоматически повторяем только явное ограничение частоты без расхода.
Историческая классификация по строке, а не по типу: транзиентное (429/5xx/таймаут/обрыв) —
повторяем с экспоненциальной паузой; перманентное (401/403/нет кредитов/битый ключ) —
сразу отдаём, повтор бессмыслен. sleep инъектируется → тесты без реального ожидания.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable

from harness.utils import diagnostics as diag

from ..types import LLMResult
from ..usage.tokens import combined_tokens

# подстроки в тексте ошибки (lower-case). Перманентные проверяются первыми.
_PERMANENT = (
    "401",
    "403",
    "invalid api key",
    "insufficient",
    "quota exceeded",
    "unauthorized",
    "forbidden",
)
_TRANSIENT = (
    "429",
    "500",
    "502",
    "503",
    "504",
    "timeout",
    "timed out",
    "connection",
    "temporar",
    "overload",
    "rate limit",
    "unavailable",
    "reset",
)


def is_transient(error: str | None) -> bool:
    """Стоит ли повторять вызов с такой ошибкой."""
    e = (error or "").lower()
    if any(m in e for m in _PERMANENT):
        return False
    return any(m in e for m in _TRANSIENT)


def is_empty_response(res: LLMResult) -> bool:
    """Успех, но модель не выдала ответ: пустой content и нет вызовов инструментов.

    Флаки reasoning-модели (напр. Qwen3.8 27b) иногда рассуждают и останавливаются,
    не выдав финальный ответ (finish_reason=stop, бюджет НЕ исчерпан) — content пустой.
    Для бенчмарка кода пустая генерация невалидна, повторяем как транзиентный сбой:
    повтор почти всегда даёт непустой ответ.
    """
    return res.success and not (res.content or "").strip() and not res.tool_calls


def with_retry(
    call: Callable[[], LLMResult],
    *,
    retries: int = 3,
    independent_trials: bool = False,
    base_delay: float = 2.0,
    sleep: Callable[[float], None] = time.sleep,
    on_retry: Callable[[int, str | None, float], None] | None = None,
) -> LLMResult:
    """Вызвать call(); при транзиентном фейле повторить до retries раз с бэкоффом.

    Возвращает первый успех либо последний фейл (исчерпали попытки / ошибка перманентна).
    base_delay * 2**attempt — экспоненциальная пауза (2, 4, 8, ...).
    """
    last = LLMResult.failure("вызов не выполнен")
    for attempt in range(retries + 1):
        answer = call()
        last = answer.model_copy(update=combined_tokens(answer, last))
        if last.success and (independent_trials or not is_empty_response(last)):
            diag.log.debug("request_succeeded", extra={"retry_number": attempt})
            return last
        # повторяем: сетевой транзиент ИЛИ успех-но-пусто (флаки reasoning, см. is_empty_response)
        empty = is_empty_response(last)
        retriable = empty or (not last.success and is_transient(last.error))
        status = re.match(r"HTTP ([1-5][0-9]{2})\b", last.error or "")
        if independent_trials:
            # Таймаут и 5xx не доказывают, что генерация не началась.
            retriable = answer.rate_limited_before_generation and is_transient(answer.error)
        fields = {"http_status": int(status[1]) if status else None, "retry_number": attempt}
        if attempt >= retries or not retriable:
            diag.log.warning("request_failed", extra=fields)
            break
        delay = base_delay * (2**attempt)
        diag.log.warning(
            "request_retry",
            extra={**fields, "retry_number": attempt + 1, "delay_ms": round(delay * 1000)},
        )
        if on_retry:
            on_retry(attempt + 1, last.error or "пустой ответ модели", delay)
        sleep(delay)
    if is_empty_response(last):
        return last.model_copy(update={"success": False, "error": "пустой ответ модели"})
    return last
