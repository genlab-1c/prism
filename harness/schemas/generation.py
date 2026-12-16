"""Структура издания, записи каталога моделей и конфигурации генерации."""

from hashlib import sha256

from pydantic import BaseModel


class Edition(BaseModel):
    """editions/<имя>.yaml — конфиг-профиль прогона."""

    name: str
    mode: str  # single-shot | agentic
    context: str  # none | mcp | ab
    scorers: list[str]  # оси, которые издание хочет считать
    leaderboard_view: str


class ModelAccess(BaseModel):
    """Канал доступа к модели (адаптер харнесса)."""

    adapter: str  # openrouter | openai_compat | gigachat | …
    endpoint: str | None = None  # для openai_compat (Ollama/vLLM)
    reasoning_effort: str | None = (
        None  # Responses API: "none" — отключить reasoning (Qwen3.6 и др.)
    )


class ModelEntry(BaseModel):
    """Запись каталога generation/models.yaml."""

    id: str
    model_key: str = ""
    model_name: str = ""
    provider: str = ""
    provider_name: str = ""
    hosting: str = ""
    model_type: str = "llm"
    api_id: str = ""
    inference: dict = {}

    def route_snapshot(self) -> dict:
        if not self.model_key:
            return {}
        return dict(
            model=self.model_key,
            provider=self.provider,
            api_id=self.api_id,
            hosting=self.hosting,
            type=self.model_type,
            adapter=self.access.adapter,
            endpoint_sha256=sha256(self.access.endpoint.encode()).hexdigest()
            if self.access.endpoint
            else None,
            inference=self.inference,
            reasoning_effort=self.access.reasoning_effort,
        )

    name: str
    vendor: str
    weights: str | None = None  # open | proprietary; полноту каталога гейтит prism check
    released: str | None = None  # дата релиза модели, YYYY-MM-DD (или YYYY-MM, если известен месяц)
    access: ModelAccess
    capabilities: dict


class Generation(BaseModel):
    """generation/: каталог моделей + числовые параметры + system-промпты."""

    profiles: dict[str, dict] = {}
    common: dict = {}
    models: dict[str, ModelEntry]
    params: dict  # параметры выпуска по умолчанию
    prompts: dict[str, str]  # категория → system-промпт
