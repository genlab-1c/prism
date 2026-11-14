"""Структура издания, записи каталога моделей и конфигурации генерации."""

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
    name: str
    vendor: str
    weights: str | None = None  # open | proprietary; полноту каталога гейтит prism check
    released: str | None = None  # дата релиза модели, YYYY-MM-DD (или YYYY-MM, если известен месяц)
    access: ModelAccess
    capabilities: dict


class Generation(BaseModel):
    """generation/: каталог моделей + числовые параметры + system-промпты."""

    models: dict[str, ModelEntry]
    params: dict  # defaults из params.yaml
    prompts: dict[str, str]  # категория → system-промпт
