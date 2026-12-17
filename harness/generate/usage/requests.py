"""Журнал запросов к моделям. Промпты, заголовки и тела ответов не записываем."""

from __future__ import annotations

import math
import time
from collections import defaultdict
from copy import copy
from uuid import uuid4

from ..adapters.base import Adapter, rate_limited_before_generation
from ..catalog import access_channel
from .tokens import parse_tokens


def _price(value):
    if isinstance(value, bool):
        return None
    try:
        amount = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return amount if math.isfinite(amount) and amount >= 0 else None


def _model_id(value):
    if not isinstance(value, str) or not value.strip():
        return None
    # В URI Yandex первый компонент — частный идентификатор каталога.
    if value.startswith("gpt://"):
        return value.removeprefix("gpt://").partition("/")[2] or None
    return value


def request_fields(body: dict) -> dict:
    """Фиксируем отправленные значения без подстановки параметров из каталога."""
    options = body.get("completionOptions") or {}
    limit = body.get("max_tokens", body.get("max_output_tokens", options.get("maxTokens")))
    return dict(
        requested_model=_model_id(body.get("model", body.get("modelUri"))),
        temperature=body.get("temperature", options.get("temperature")),
        max_tokens=int(limit) if isinstance(limit, str) and limit.isdecimal() else limit,
        reasoning_effort=body.get("reasoning_effort"),
    )


def response_usage(response, channel: str) -> dict:
    from harness.schemas.inference import reported_quantization

    data = response.body if response is not None and isinstance(response.body, dict) else {}
    result = data.get("result") if channel == "yandexgpt" else data
    result = result if isinstance(result, dict) else {}
    usage = result.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    tokens = parse_tokens(usage)
    # Поле cost без валюты трактуем как USD только для OpenRouter.
    usd = usage.get("cost_usd", usage.get("cost") if channel == "openrouter" else None)
    choices = result.get("choices") or result.get("alternatives")
    choice = choices[0] if isinstance(choices, list) and choices else None
    choice = choice if isinstance(choice, dict) else {}
    return dict(
        before_generation=response is not None and rate_limited_before_generation(response),
        reported_model=_model_id(result.get("model")),
        model_version=_model_id(result.get("modelVersion")),
        finish_reason=choice.get("finish_reason") or choice.get("status") or result.get("status"),
        status=response.status_code if response is not None else None,
        quantization=reported_quantization(data.get("quantization")),
        provider=data.get("provider") if isinstance(data.get("provider"), str) else None,
        request_id=data.get("id") if isinstance(data.get("id"), str) else None,
        tokens_input=tokens.tokens_input,
        tokens_output=tokens.tokens_output,
        tokens_cached=tokens.tokens_cached,
        tokens_fresh=tokens.fresh,
        tokens_cache_write=tokens.tokens_cache_write,
        reasoning_tokens=tokens.tokens_reasoning,
        cost_usd=_price(usd),
        cost_rub=_price(usage.get("cost_rub")),
    )


class TrialTransport:
    """Все HTTP-попытки генерации одного испытания, включая повторы."""

    def __init__(self, transport, calls, channel, *, session_id=None):
        self.transport = transport
        self.calls = calls
        self.channel = channel
        self._service_stage = None
        self.session_id = None
        if channel == "openrouter":
            self.session_id = (
                session_id or (calls[-1].get("session_id") if calls else None) or uuid4().hex
            )

    def request(self, method, url, *, json=None, **kwargs):
        # В частности, не регистрируем обмен ключа на OAuth-токен GigaChat.
        if not isinstance(json, dict):
            return self.transport.request(method, url, json=json, **kwargs)
        from harness.utils.diagnostics import log

        stage = "metadata" if json.get("tools") or json.get("functions") else "code"
        if self.channel == "naparnik":
            # Создание беседы не является генерацией. Ответы инструмента
            # продолжают исходный этап и не повторяют объявление tools.
            if json.get("role") == "user":
                self._service_stage = stage
            elif json.get("role") == "tool":
                stage = self._service_stage
            else:
                return self.transport.request(method, url, json=json, **kwargs)
        row = dict(
            channel=self.channel, stage=stage, session_id=self.session_id, **request_fields(json)
        )
        if self.session_id:
            json = {**json, "session_id": self.session_id}
        from harness.schemas.inference import InferenceProfile

        candidate = getattr(self.transport, "profile", None)
        profile = candidate if isinstance(candidate, InferenceProfile) else None
        if profile is not None:
            row.update(
                requested_endpoint=profile.endpoint,
                requested_quantization=profile.quantization,
                route_status="unverified",
                max_tokens=profile.metadata_max_tokens
                if stage == "metadata"
                else row["max_tokens"],
            )
        self.calls.append(row)
        start = time.monotonic()
        try:
            response = self.transport.request(method, url, json=json, **kwargs)
        except Exception as exc:
            row["error_type"] = type(exc).__name__
            log.warning(
                "transport_failed", extra={"error_type": type(exc).__name__, "stage": stage}
            )
            row.update(response_usage(None, self.channel))
            raise
        finally:
            row["elapsed_s"] = round(time.monotonic() - start, 3)
        row.update(response_usage(response, self.channel))
        if profile is not None:
            row["route_status"] = profile.status(row.get("provider"), row.get("quantization"))
            if row["route_status"] in ("unverified", "mismatch"):
                log.warning(
                    "route_" + row["route_status"],
                    extra={"stage": stage, "http_status": row.get("status")},
                )
        log.debug(
            "api_response",
            extra={
                "stage": stage,
                "http_status": row.get("status"),
                "elapsed_ms": round(row["elapsed_s"] * 1000),
            },
        )
        return response


def trial_adapter(adapter, channel, calls, endpoint=None, *, session_id=None):
    if not isinstance(adapter, Adapter) or adapter.name == "mock":
        return adapter
    channel = access_channel(channel, endpoint or getattr(adapter, "base_url", ""))
    # Копия сохраняет OAuth-токен и оставляет журнал предыдущей попытки независимым.
    adapter = copy(adapter)
    transport = adapter.transport
    if isinstance(transport, TrialTransport):
        transport = transport.transport
    adapter.transport = TrialTransport(transport, calls, channel, session_id=session_id)
    return adapter


def summarize_channels(calls) -> dict:
    by_channel = defaultdict(list)
    for row in calls:
        # Старые openrouter_requests не содержали channel.
        by_channel[row.get("channel", "openrouter")].append(row)
    return {name: summarize_requests(rows) for name, rows in by_channel.items()}


def summarize_requests(calls: list[dict]) -> dict:
    """Суммы по известным значениям. Для доли кэша берём только покрытые запросы."""
    result = {}
    for stage in ("metadata", "code"):
        rows = [r for r in calls if r["stage"] == stage]
        if not rows:
            continue
        known = [r for r in rows if r.get("tokens_fresh") is not None]
        costs = [r["cost_usd"] for r in rows if r.get("cost_usd") is not None]
        rub = [r["cost_rub"] for r in rows if r.get("cost_rub") is not None]
        writes = [r["tokens_cache_write"] for r in rows if r.get("tokens_cache_write") is not None]
        tokens = sum(r["tokens_input"] for r in known)
        cached = sum(r["tokens_cached"] for r in known)
        result[stage] = dict(
            requests=len(rows),
            cache_known=len(known),
            tokens_cached=cached if known else None,
            tokens_fresh=tokens - cached if known else None,
            cache_read_ratio=cached / tokens if tokens else None,
            write_known=len(writes),
            tokens_cache_write=sum(writes) if writes else None,
            cost_known=len(costs),
            rub_known=len(rub),
            known_cost_rub=round(sum(rub), 12) if rub else None,
            known_cost_usd=round(sum(costs), 12) if costs else None,
        )
    return result
