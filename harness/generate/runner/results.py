"""Схема результатов генерации — совпадает с тем, что читает скорер (orchestrate.run).

Это шов между слоями: генерация пишет experiment_*.json в этой схеме, скорер
её потребляет без изменений. Поэтому ключи и вложенность важны (см. существующие файлы).
"""

from __future__ import annotations

from typing import Literal

from pydantic import AliasChoices, BaseModel, Field, computed_field, model_validator

from ..context.discovery import discovery_stats
from ..usage.pricing import RUB_PER_USD
from ..usage.requests import summarize_channels
from ..usage.tokens import combined_tokens


class RunResult(BaseModel):
    """Один прогон генерации (task × model × run)."""

    run_index: int
    # В архивных результатах исход определяется по success и response.
    outcome: Literal["solution", "refused", "token_limit", "unresolved"] | None = None
    runtime: dict[str, str | None] | None = None
    api_requests: list[dict] = Field(
        default_factory=list, validation_alias=AliasChoices("api_requests", "openrouter_requests")
    )
    generation_messages: list[dict] = Field(default_factory=list)
    context_stop: str = ""
    context_trace: list[dict] = Field(default_factory=list)
    context_objects: list[str] = Field(default_factory=list)
    context_tokens_input: int = 0
    context_tokens_output: int = 0
    context_tokens_total: int = 0
    context_elapsed_time: float = 0.0
    context_cost: float = 0.0
    seed: int | None = None
    temperature: float = 0.0
    response: str = ""
    response_hash: str = ""
    tokens_input: int = 0
    tokens_output: int = 0
    tokens_total: int = 0
    # Детализация от провайдера (не все отдают → значения по умолчанию, старые рулоны валидны).
    # tokens_reasoning входит в tokens_output, tokens_cached — в tokens_input.
    tokens_reasoning: int = 0
    tokens_cached: int = 0
    tokens_cache_write: int = 0
    reasoning: str = ""  # текст рассуждений, если провайдер его отдаёт
    finish_reason: str = ""  # length → ответ обрезан потолком max_tokens, а не завершён
    system_fingerprint: str = ""
    cost_reported: float | None = (
        None  # стоимость по данным канала; валюта канальная, в баллы не идёт
    )
    elapsed_time: float = 0.0
    cost_input: float = 0.0
    cost_output: float = 0.0
    cost_total: float = 0.0
    success: bool = True
    error: str | None = None
    # Условия прогона (провенанс): чем запрос был ограничен и как настроен канал.
    # Нужны для сопоставимости: дефолт max_tokens в params.yaml рос 4096 → 16384 → 32768 →
    # 65536, и под низким потолком reasoning-модели отдавали пустой ответ. Без этих полей
    # условие восстанавливается только по датам файлов чекпойнтов.
    max_tokens: int = 0  # 0 — условие неизвестно (запись старше поля)
    reasoning_effort: str = ""  # ручка КАНАЛА, не факт о модели
    generated_at: str = ""  # ISO-время ответа модели
    provenance: str = ""  # "" измерено при генерации | "восстановлено" дозаполнено постфактум

    @property
    def session_id(self) -> str | None:
        return self.api_requests[-1].get("session_id") if self.api_requests else None

    @model_validator(mode="after")
    def check_outcome(self):
        if self.outcome == "solution" and not (self.success and self.response.strip()):
            raise ValueError("Для решения требуется ответ модели")
        if self.outcome in ("refused", "token_limit", "unresolved") and (
            self.success or self.response.strip()
        ):
            raise ValueError("Исход без решения несовместим с успешным ответом")
        return self

    @property
    def completed(self) -> bool:
        return self.outcome in ("refused", "token_limit") or (
            self.success and bool(self.response.strip())
        )

    @property
    def protected(self) -> bool:
        """Спорный исход не завершает план, но повторять запрос автоматически нельзя."""
        return self.completed or self.outcome == "unresolved"

    @property
    def context_total(self) -> int:
        return self.context_tokens_total or self.context_tokens_input + self.context_tokens_output

    @computed_field
    @property
    def discovery(self) -> dict:
        return discovery_stats(self.context_trace, self.context_stop)


class DeterminismResult(BaseModel):
    """Детерминизм по прогонам одной пары (задача, модель)."""

    total_runs: int
    unique_responses: int
    match_rate: float
    most_common_hash: str = ""
    most_common_count: int = 0
    hashes: list[str] = Field(default_factory=list)

    @property
    def match_percent(self) -> float:
        return round(self.match_rate * 100, 1)

    @property
    def is_deterministic(self) -> bool:
        return self.unique_responses <= 1 and self.total_runs > 0


class TaskResult(BaseModel):
    """Результат одной пары (задача, модель): все прогоны + детерминизм + контекст."""

    task_id: str
    task_name: str
    model_id: str
    model_name: str
    route: dict = Field(default_factory=dict)
    context_loaded: bool = False
    context_objects: list[str] = Field(default_factory=list)
    context_analysis_cost: float = 0.0
    runs: list[RunResult] = Field(default_factory=list)
    determinism: DeterminismResult | None = None
    total_tokens: int = 0
    total_cost: float = 0.0
    avg_time: float = 0.0

    def record_run(self, run: RunResult) -> None:
        """При resume заменяем ответ, сохраняя затраты с прошлой контрольной точки."""
        index = run.run_index
        if not 0 <= index <= len(self.runs):
            raise ValueError("Нарушена последовательность попыток")
        if index < len(self.runs) and self.runs[index].protected:
            raise ValueError("Попытка уже завершена")
        self.context_analysis_cost += run.context_cost
        if index == len(self.runs):
            self.runs.append(run)
        else:
            old = self.runs[index]
            extra = {
                **combined_tokens(run, old),
                "api_requests": old.api_requests + run.api_requests,
            }
            for name in (
                "cost_input",
                "cost_output",
                "cost_total",
                "context_cost",
                "context_tokens_input",
                "context_tokens_output",
            ):
                extra[name] = getattr(run, name) + getattr(old, name)
            extra["context_tokens_total"] = run.context_total + old.context_total
            self.runs[index] = run.model_copy(update=extra)
        self.calculate_aggregates()

    def calculate_aggregates(self) -> None:
        ok = [r for r in self.runs if r.success]
        self.total_tokens = sum(r.tokens_total + r.context_total for r in self.runs)
        # стоимость = кодогенерация + агентный сбор контекста (кат. B)
        self.total_cost = sum(r.cost_total for r in self.runs) + self.context_analysis_cost
        self.avg_time = round(sum(r.elapsed_time for r in ok) / len(ok), 3) if ok else 0.0


class ExperimentResult(BaseModel):
    """Эксперимент целиком — то, что пишется в experiment_*.json."""

    experiment_name: str
    category: str
    release: str = ""
    audit: dict = Field(default_factory=dict)
    prompt_profile: dict = Field(default_factory=dict)
    task_hashes: dict[str, str] = Field(default_factory=dict)
    timestamp: str
    models_used: list[str] = Field(default_factory=list)
    tasks_count: int = 0
    runs_per_task: int = 0
    task_results: list[TaskResult] = Field(default_factory=list)
    total_tokens: int = 0
    total_cost: float = 0.0
    total_time: float = 0.0

    api_usage: dict = Field(default_factory=dict)
    rub_per_usd: float = RUB_PER_USD

    @model_validator(mode="before")
    @classmethod
    def migrate_usage(cls, data):
        if isinstance(data, dict) and "api_usage" not in data and data.get("openrouter_usage"):
            return {**data, "api_usage": {"openrouter": data["openrouter_usage"]}}
        return data

    def calculate_totals(self) -> None:
        # Старые эксперименты могут содержать только готовую сводку без журнала.
        summary = summarize_channels(
            call for t in self.task_results for run in t.runs for call in run.api_requests
        )
        if summary:
            self.api_usage = summary
        self.total_tokens = sum(t.total_tokens for t in self.task_results)
        self.total_cost = sum(t.total_cost for t in self.task_results)
