"""Явный маршрут OpenRouter и журнал фактических HTTP-вызовов CLI."""

import json as codec
import threading
import time
from copy import copy
from datetime import datetime

from harness.generate.runner.engine import GenerationRunner
from harness.generate.usage.requests import response_usage


class RouteJournal:
    """Общий для потоков журнал. Суммы относятся только к записанным запросам."""

    def __init__(self):
        self.lock = threading.Lock()
        self.cost = 0.0
        self.unknown = 0

    def append(self, path, row):
        with self.lock:
            if row["cost_usd"] is None:
                self.unknown += 1
            else:
                self.cost += row["cost_usd"]
            if path is None:
                return
            with path.open("a", encoding="utf-8") as file:
                file.write(codec.dumps(row, ensure_ascii=False) + "\n")


class RoutedTransport:
    def __init__(self, transport, provider, journal, path, pair, key, metadata_max_tokens=None):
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
        start = time.monotonic()
        row = dict(
            at=datetime.now().astimezone().isoformat(),
            model_key=self.key,
            task_id=self.pair.task_id,
            run=self.pair.run,
            call=self.calls,
            stage="metadata" if json.get("tools") else "code",
            requested_provider=self.provider,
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
                **response_usage(response, "openrouter"),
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
            self.journal.append(self.path, row)


class RoutedRunner(GenerationRunner):
    """Фабрика создаёт отдельный адаптер для каждой пары в рабочем потоке."""

    def __init__(self, provider, metadata_max_tokens=None, **kwargs):
        if not provider or not provider.strip():
            raise ValueError("Требуется провайдер OpenRouter")
        if metadata_max_tokens is not None and metadata_max_tokens < 1:
            raise ValueError("Лимит поиска метаданных должен быть положительным")
        super().__init__(**kwargs)
        provider = provider.strip()
        self.route_settings = {"provider": provider, "metadata_max_tokens": metadata_max_tokens}
        self.journal = RouteJournal()
        self.provider = provider
        self.metadata_max_tokens = metadata_max_tokens

    def _pair_adapter(self, key, entry, context):
        if entry.access.adapter != "openrouter":
            raise ValueError("Маршрут разрешён только для моделей OpenRouter")
        adapter = copy(super()._pair_adapter(key, entry, context))
        adapter.transport = RoutedTransport(
            adapter.transport,
            self.provider,
            self.journal,
            context.journal,
            context,
            key,
            self.metadata_max_tokens,
        )
        return adapter
