"""Явный маршрут OpenRouter или AITUNNEL и журнал фактических HTTP-вызовов CLI."""

import threading
import time
from copy import copy
from datetime import datetime

from harness.generate.runner.engine import GenerationRunner
from harness.generate.usage.requests import response_usage
from harness.schemas.inference import InferenceProfile
from harness.utils.json_io import append_jsonl


class RouteJournal:
    """Общий для потоков журнал. Суммы относятся только к записанным запросам."""

    def __init__(self):
        self.lock = threading.Lock()
        self.cost = 0.0
        self.unknown = 0
        self.rub = 0.0

    def append(self, path, row):
        with self.lock:
            if row.get("cost_rub") is not None and row["cost_usd"] is None:
                self.rub += row["cost_rub"]
            elif row["cost_usd"] is None:
                self.unknown += 1
            else:
                self.cost += row["cost_usd"]
            if path is not None:
                append_jsonl(path, row)


class RoutedTransport:
    def __init__(
        self,
        transport,
        provider,
        journal,
        path,
        pair,
        key,
        metadata_max_tokens=None,
        *,
        gateway="openrouter",
        quantization=None,
        reasoning_effort=None,
    ):
        self.profile = InferenceProfile(
            quantization=quantization,
            gateway=gateway,
            endpoint=provider,
            metadata_max_tokens=metadata_max_tokens or 4096,
            reasoning_effort=reasoning_effort,
        )
        self.transport = transport
        self.provider = provider
        self.journal = journal
        self.path = path
        self.pair = pair
        self.key = key
        self.metadata_max_tokens = metadata_max_tokens
        self.calls = 0

    def request(self, method, url, *, json, **kwargs):
        self.calls += 1
        if json.get("tools") and self.metadata_max_tokens is not None:
            json = {**json, "max_tokens": self.metadata_max_tokens}
        route = {"only": [self.provider], "allow_fallbacks": False}
        if self.profile.quantization:
            route["quantizations"] = [self.profile.quantization]
        if self.profile.reasoning_effort is not None:
            route["require_parameters"] = True
        start = time.monotonic()
        row = dict(
            at=datetime.now().astimezone().isoformat(),
            model_key=self.key,
            task_id=self.pair.task_id,
            run=self.pair.run,
            call=self.calls,
            stage="metadata" if json.get("tools") else "code",
            requested_provider=self.provider,
            channel=self.profile.gateway,
            requested_endpoint=self.profile.endpoint,
            requested_quantization=self.profile.quantization,
            reasoning_effort=json.get("reasoning_effort"),
            temperature=json.get("temperature"),
            session_id=json.get("session_id"),
            max_tokens=json.get("max_tokens"),
            cost_usd=None,
            provider=None,
            finish_reason=None,
        )
        try:
            response = self.transport.request(
                method, url, json={**json, "provider": route}, **kwargs
            )
            data = response.body if isinstance(response.body, dict) else {}
            choices = data.get("choices")
            choice = (
                choices[0]
                if isinstance(choices, list) and choices and isinstance(choices[0], dict)
                else {}
            )
            message = choice.get("message")
            message = message if isinstance(message, dict) else {}
            content = message.get("content")
            if isinstance(content, str):
                content = content.strip()
            row.update(
                **response_usage(response, self.profile.gateway),
                finish_reason=choice.get("finish_reason"),
                native_finish_reason=choice.get("native_finish_reason"),
                empty=not content and not message.get("tool_calls"),
            )
            return response
        except Exception as exc:
            row["error_type"] = type(exc).__name__
            raise
        finally:
            row["elapsed_s"] = round(time.monotonic() - start, 3)
            row["route_status"] = self.profile.status(row.get("provider"), row.get("quantization"))
            self.journal.append(self.path, row)


class RoutedRunner(GenerationRunner):
    """Фабрика создаёт отдельный адаптер для каждой пары в рабочем потоке."""

    def __init__(
        self,
        provider,
        metadata_max_tokens=None,
        *,
        gateway="openrouter",
        quantization=None,
        reasoning_effort=None,
        **kwargs,
    ):
        if not provider or not provider.strip():
            raise ValueError("Требуется исполнитель агрегатора")
        if metadata_max_tokens is not None and metadata_max_tokens < 1:
            raise ValueError("Лимит поиска метаданных должен быть положительным")
        super().__init__(**kwargs)
        provider = provider.strip()
        if reasoning_effort is not None:
            from ..adapters.registry import REASONING_EFFORTS

            if reasoning_effort not in REASONING_EFFORTS:
                raise ValueError("Неизвестный уровень рассуждения")
            self.models = {
                k: m.model_copy(
                    update={
                        "access": m.access.model_copy(update={"reasoning_effort": reasoning_effort})
                    }
                )
                if m.provider == gateway
                else m
                for k, m in self.models.items()
            }
        self.route_settings = {"provider": provider, "metadata_max_tokens": metadata_max_tokens}
        self.profile = InferenceProfile(
            quantization=quantization,
            gateway=gateway,
            endpoint=provider,
            metadata_max_tokens=metadata_max_tokens or 4096,
        )
        if quantization:
            self.route_settings["quantization"] = quantization
        self.route_log_channel = gateway
        self.journal = RouteJournal()
        self.provider = provider
        self.metadata_max_tokens = metadata_max_tokens

    def _selection(self, category, model_keys, task_ids, release, runs):
        selection = super()._selection(category, model_keys, task_ids, release, runs)
        limit = self.metadata_max_tokens or self.conditions.metadata_max_tokens
        self.profile = self.profile.model_copy(update={"metadata_max_tokens": limit})
        self.route_settings["metadata_max_tokens"] = limit
        return selection

    def _route(self, key):
        route = super()._route(key)
        if route["provider"] != self.profile.gateway:
            raise ValueError("Канал модели не соответствует профилю инференса")
        route["inference_profile"] = {
            **self.profile.model_dump(exclude_none=True),
            "reasoning_effort": route["reasoning_effort"],
        }
        return route

    def _pair_adapter(self, key, entry, context):
        if entry.provider != self.profile.gateway:
            raise ValueError("Канал модели не соответствует профилю инференса")
        adapter = copy(super()._pair_adapter(key, entry, context))
        adapter.reasoning_effort = entry.access.reasoning_effort
        adapter.transport = RoutedTransport(
            adapter.transport,
            self.provider,
            self.journal,
            context.journal,
            context,
            key,
            self.profile.metadata_max_tokens,
            gateway=self.profile.gateway,
            quantization=self.profile.quantization,
            reasoning_effort=entry.access.reasoning_effort,
        )
        return adapter
