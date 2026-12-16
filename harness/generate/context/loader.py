"""Агентный загрузчик контекста — режим «найти нужное среди многих».

Модели дают задачу + инструменты MetadataProvider (+ finish_research); она сама
навигирует по метаданным (list/search/structure), а когда собрала достаточно — зовёт
finish_research. Собранные структуры объектов идут в контекст генерации кода.

Развязан от провайдера и от модели: на вход — любой Adapter (LLM) и любой
MetadataProvider. Синхронный (adapter.chat синхронный). Метрики сохранены: итерации,
вызовы инструментов, токены, выбранные объекты — материал для оси «навигация».
"""

from __future__ import annotations

import time
from collections.abc import Callable

from pydantic import BaseModel, Field

from harness.utils import diagnostics as diag

from ..adapters.base import Adapter
from ..adapters.retry import with_retry
from ..types import ChatMessage
from .base import MetadataProvider

FINISH_TOOL = {
    "type": "function",
    "function": {
        "name": "finish_research",
        "description": "Завершить исследование метаданных, когда собрано достаточно для кода.",
        "parameters": {
            "type": "object",
            "properties": {
                "summary": {"type": "string", "description": "какие объекты используешь и почему"}
            },
            "required": ["summary"],
        },
    },
}

# инструменты-исследования, чьи результаты складываются в контекст (не служебные)
_STRUCTURE_TOOL = "get_object_structure"


class ContextResult(BaseModel):
    """Итог сбора контекста агентом."""

    success: bool
    context_text: str = ""
    objects_loaded: list[str] = Field(default_factory=list)
    summary: str = ""  # резюме из finish_research
    stop_reason: str = "round_limit"
    iterations: int = 0
    tool_calls: int = 0
    trace: list[dict] = Field(default_factory=list)
    tokens: int = 0
    tokens_input: int = 0  # для учёта стоимости агентного сбора (кат. B)
    tokens_output: int = 0
    error: str | None = None


class AgenticContextLoader:
    DEFAULT_RETRIES = 5

    def __init__(
        self,
        adapter: Adapter,
        provider: MetadataProvider,
        model_id: str,
        *,
        system_prompt: str | None = None,
        user_template: str | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.0,
        independent_trials: bool = False,
        max_iterations: int = 8,
        max_objects: int = 5,
        unique_structures: bool = True,
        max_context_chars: int = 15000,
        on_event: Callable[[str, dict], None] | None = None,
    ):
        self.adapter = adapter
        self.provider = provider
        self.model_id = model_id
        if system_prompt is None or user_template is None:
            from harness.bank.conditions import load_conditions

            default = load_conditions()
            if not default.discovery:
                raise ValueError("Не задан профиль поиска по умолчанию")
            system_prompt = system_prompt or default.search
            user_template = user_template or default.discovery.metadata_user
        self.system_prompt = system_prompt
        self.user_template = user_template
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.independent_trials = independent_trials
        self.max_iterations = max_iterations
        self.max_objects = max_objects
        self.unique_structures = unique_structures
        self.max_context_chars = max_context_chars
        self.on_event = on_event

    def _emit(self, kind: str, **data: object) -> None:
        if self.on_event is not None:
            self.on_event(kind, data)

    def load(self, task_prompt: str) -> ContextResult:
        tools = self._tools()
        messages = [
            ChatMessage.system(self.system_prompt),
            ChatMessage.user(self.user_template.format(task=task_prompt)),
        ]
        res = ContextResult(success=True)
        collected: list[str] = []

        for it in range(self.max_iterations):
            res.iterations = it + 1
            diag.log.debug("metadata_round", extra={"round": it + 1})
            self._emit("model_start", iteration=it + 1, max_iterations=self.max_iterations)

            def call_model(iteration: int = it + 1):
                out = self.adapter.chat(
                    self.model_id,
                    messages,
                    temperature=self.temperature,
                    tools=tools,
                    max_tokens=self.max_tokens,
                )
                if not out.success:
                    res.trace.append(
                        {
                            "iteration": iteration,
                            "kind": "api_error",
                            "error": out.error,
                            "elapsed_time": out.elapsed,
                        }
                    )
                return out

            out = with_retry(
                call_model, retries=self.DEFAULT_RETRIES, independent_trials=self.independent_trials
            )
            res.tokens += out.tokens_total
            res.tokens_input += out.tokens_input
            res.tokens_output += out.tokens_output
            raw = out.raw or {}
            res.trace.append(
                {
                    "iteration": it + 1,
                    "kind": "model",
                    "tokens_input": out.tokens_input,
                    "tokens_output": out.tokens_output,
                    "tokens_total": out.tokens_total,
                    "tokens_cached": out.tokens_cached,
                    "tokens_cache_write": out.tokens_cache_write,
                    "tokens_reasoning": out.tokens_reasoning,
                    "finish_reason": out.finish_reason,
                    "provider": raw.get("provider"),
                    "request_id": raw.get("id"),
                    "elapsed_time": out.elapsed,
                    "success": out.success,
                }
            )
            self._emit(
                "model_done",
                iteration=it + 1,
                tokens_input=out.tokens_input,
                tokens_output=out.tokens_output,
                success=out.success,
            )
            if not out.success:
                diag.log.warning("metadata_failed", extra={"round": it + 1})
                return ContextResult(
                    success=False,
                    error=out.error,
                    iterations=res.iterations,
                    tokens=res.tokens,
                    tokens_input=res.tokens_input,
                    tokens_output=res.tokens_output,
                    trace=res.trace,
                )
            if self.independent_trials and not out.tool_calls and not out.content.strip():
                if out.refused:
                    res.success = False
                    res.stop_reason = "refused"
                    res.error = "отказ модели при поиске"
                elif out.finish_reason in ("length", "max_tokens"):
                    res.stop_reason = "token_limit"
                else:
                    res.success = False
                    res.stop_reason = "unresolved"
                    res.error = "необъяснимый пустой ответ при поиске"
                break
            if not out.tool_calls:
                res.stop_reason = "no_calls"
                break  # модель не зовёт инструменты — закончили

            messages.append(ChatMessage.assistant(out.content or "", tool_calls=out.tool_calls))
            stop = self._turn(out.tool_calls, messages, res, collected)
            if stop:
                res.stop_reason = stop
                break
        if res.stop_reason.endswith("_limit"):
            diag.log.info(
                "metadata_limit", extra={"round": res.iterations, "reason": res.stop_reason}
            )
        diag.log.debug(
            "metadata_finished", extra={"round": res.iterations, "count": res.tool_calls}
        )
        res.context_text = "\n\n---\n\n".join(collected)
        return res

    def _tools(self):
        return self.provider.tools() + [FINISH_TOOL]

    def _turn(self, calls, messages, res, collected):
        for tc in calls:
            res.tool_calls += 1
            args = tc.arguments
            self._emit(
                "tool", iteration=res.iterations, name=tc.name, object=str(args.get("name", ""))
            )
            res.trace.append(
                {"iteration": res.iterations, "kind": "tool", "name": tc.name, "arguments": args}
            )
            if tc.name == "finish_research":
                res.stop_reason = "finish_research"
                res.summary = args.get("summary", "")
                return res.stop_reason
            started = time.monotonic()
            result_text = self.provider.call(tc.name, args)
            duration = time.monotonic() - started
            res.trace[-1].update(result=result_text, elapsed_time=duration)
            arg = args.get("name") or args.get("query") or args.get("kind") or ""
            label = " ".join(str(arg).split())[:65]
            count = 0 if result_text.startswith("(") else len(result_text.splitlines())
            detail = (
                ("не найден" if "не найден" in result_text else f"{len(result_text)} симв.")
                if tc.name == _STRUCTURE_TOOL
                else f"{count} объект."
            )
            self._emit(
                "tool_result",
                summary=f"{tc.name}({label}) · {detail} · {duration * 1000:.2f} мс",
            )
            messages.append(
                ChatMessage.tool_response(result_text, tool_call_id=tc.id, name=tc.name)
            )

            # в контекст идут только успешные структуры объектов
            if tc.name == _STRUCTURE_TOOL and "не найден" not in result_text:
                if self.unique_structures and result_text in collected:
                    res.trace[-1]["duplicate"] = True
                    continue
                collected.append(result_text)
                res.objects_loaded.append(args.get("name", ""))
                if len(res.objects_loaded) >= self.max_objects:
                    res.stop_reason = "object_limit"
                    return res.stop_reason
                if sum(len(c) for c in collected) >= self.max_context_chars:
                    res.stop_reason = "character_limit"
                    return res.stop_reason
        return ""
