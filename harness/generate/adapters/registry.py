"""Сборка адаптера по имени из models.yaml (access.adapter) + креды из окружения.

Креды — только из env (не в репозитории); .env подхватывается автоматически (см.
harness/settings.py):
  openrouter    OPENROUTER_API_KEY
  openai_compat OPENAI_COMPAT_API_KEY (необязательно для локали) + endpoint из access
  gigachat      GIGACHAT_AUTH_KEY [+ GIGACHAT_SCOPE]
  yandexgpt     YANDEX_API_KEY + YANDEX_FOLDER_ID
  yandex_responses  YANDEX_API_KEY + YANDEX_FOLDER_ID (Responses API: gpt-oss и др.)
  naparnik      ONEC_NAPARNIK_API_KEY (публичный API code.1c.ai)
  taotoken_coding  TAOTOKEN_CODING_API_KEY (TaoToken Coding, api.taotoken.net/coding/v1)
  kimi_code     KIMI_CODE_API_KEY (подписка Kimi Code, api.kimi.ai/coding/v1)
"""

from __future__ import annotations

import os

from harness.settings import credentials_env

from .base import Adapter
from .gigachat import GigaChatAdapter
from .naparnik import NaparnikAdapter
from .openai_compat import OpenAICompatAdapter
from .transport import RequestsTransport, Transport
from .yandex_responses import YandexResponsesAdapter
from .yandexgpt import YandexGPTAdapter

ADAPTERS = (
    "openrouter",
    "openai_compat",
    "gigachat",
    "yandexgpt",
    "yandex_responses",
    "naparnik",
    "taotoken_coding",
    "kimi_code",
)

# Какие переменные окружения требует каждый адаптер, чтобы вообще построиться.
# Единый источник для предполётных проверок (prism doctor / ping): пусто — кред
# не нужно (openai_compat ходит на локальный endpoint, ключ опционален).
ADAPTER_REQUIRED_KEYS: dict[str, list[str]] = {
    "openrouter": ["OPENROUTER_API_KEY"],
    "openai_compat": [],
    "gigachat": ["GIGACHAT_AUTH_KEY"],
    "yandexgpt": ["YANDEX_API_KEY", "YANDEX_FOLDER_ID"],
    "yandex_responses": ["YANDEX_API_KEY", "YANDEX_FOLDER_ID"],
    "naparnik": ["ONEC_NAPARNIK_API_KEY"],
    "taotoken_coding": ["TAOTOKEN_CODING_API_KEY"],
    "kimi_code": ["KIMI_CODE_API_KEY"],
}

_OPENROUTER_BASE = "https://openrouter.ai/api/v1"

# Допустимые уровни рассуждений (access.reasoning_effort). Значение уходит в тело как есть;
# набор гейтит prism check — иначе опечатка всплыла бы 400-й уже на боевом прогоне.
REASONING_EFFORTS = ("none", "low", "medium", "high", "xhigh", "max")

# Какой прокси использовать на адаптер: RU — отечественный (Yandex, GigaChat),
# INTL — зарубежный (OpenRouter). openai_compat — локальный сервер, без прокси.
_PROXY_ENV = {
    "yandexgpt": "PRISM_PROXY_RU",
    "yandex_responses": "PRISM_PROXY_RU",
    "gigachat": "PRISM_PROXY_RU",
    "naparnik": "PRISM_PROXY_RU",
    "openrouter": "PRISM_PROXY_INTL",
    "kimi_code": "PRISM_PROXY_INTL",
}


class AdapterConfigError(RuntimeError):
    """Не хватает кред/настроек для адаптера (понятная ошибка вместо падения в сети)."""


def _require(env: dict, key: str, adapter: str) -> str:
    val = env.get(key)
    if not val:
        raise AdapterConfigError(f"адаптер {adapter}: в окружении нет {key}")
    return val


def build_adapter(
    adapter_name: str,
    *,
    endpoint: str | None = None,
    reasoning_effort: str | None = None,
    env: dict | None = None,
    transport: Transport | None = None,
    timeout: int = 120,
) -> Adapter:
    """Сконструировать адаптер по имени. endpoint — из access.endpoint (для openai_compat);
    reasoning_effort — из access.reasoning_effort (Responses API: "none" гасит reasoning)."""
    env = credentials_env() if env is None else env

    # Потолок ожидания ответа. Медленной модели 120 с не хватает, и ретраи не спасают — каждая
    # попытка упирается в тот же потолок, прогон остаётся неполным. PRISM_HTTP_TIMEOUT поднимает
    # его на весь прогон (рантайм-ручка, как PRISM_CONCURRENCY); мусор в значении игнорируем,
    # чтобы опечатка в .env не валила генерацию.
    raw = os.environ.get("PRISM_HTTP_TIMEOUT", "").strip()
    if raw.isdigit():
        timeout = max(timeout, int(raw))

    # прокси на группу каналов: явный transport (тесты) приоритетнее; иначе при заданном
    # PRISM_PROXY_* строим транспорт с прокси, без него — None (адаптер берёт default_transport)
    if transport is None:
        proxy = env.get(_PROXY_ENV.get(adapter_name, ""))
        if proxy:
            transport = RequestsTransport(proxy=proxy)

    if adapter_name == "openrouter":
        return OpenAICompatAdapter(
            base_url=_OPENROUTER_BASE,
            api_key=_require(env, "OPENROUTER_API_KEY", adapter_name),
            transport=transport,
            timeout=timeout,
            extra_headers={
                "HTTP-Referer": "https://github.com/genlab-1c/prism",
                "X-Title": "PRISM",
            },
            reasoning_effort=reasoning_effort,
        )

    if adapter_name == "openai_compat":
        if not endpoint:
            raise AdapterConfigError("адаптер openai_compat: не задан access.endpoint")
        return OpenAICompatAdapter(
            base_url=endpoint,
            api_key=env.get("OPENAI_COMPAT_API_KEY"),
            transport=transport,
            timeout=timeout,
            reasoning_effort=reasoning_effort,
        )

    if adapter_name == "gigachat":
        # Российский корневой сертификат — боевой транспорт без проверки CA (см. transport.py).
        # Верхний блок прокси строит транспорт с verify=True по умолчанию, поэтому для GigaChat
        # пересобираем его с verify=False, сохраняя прокси. Фейковый транспорт из тестов
        # (не RequestsTransport) не трогаем.
        if transport is None or isinstance(transport, RequestsTransport):
            transport = RequestsTransport(verify=False, proxy=env.get("PRISM_PROXY_RU"))
        return GigaChatAdapter(
            auth_key=_require(env, "GIGACHAT_AUTH_KEY", adapter_name),
            scope=env.get("GIGACHAT_SCOPE", "GIGACHAT_API_PERS"),
            transport=transport,
            timeout=timeout,
        )

    if adapter_name == "yandexgpt":
        return YandexGPTAdapter(
            api_key=_require(env, "YANDEX_API_KEY", adapter_name),
            folder_id=_require(env, "YANDEX_FOLDER_ID", adapter_name),
            transport=transport,
            timeout=timeout,
        )

    if adapter_name == "yandex_responses":
        return YandexResponsesAdapter(
            api_key=_require(env, "YANDEX_API_KEY", adapter_name),
            folder_id=_require(env, "YANDEX_FOLDER_ID", adapter_name),
            reasoning_effort=reasoning_effort,
            transport=transport,
            timeout=max(timeout, 300),  # reasoning может быть долгим → даём время
        )

    if adapter_name == "naparnik":
        return NaparnikAdapter(
            api_key=_require(env, "ONEC_NAPARNIK_API_KEY", adapter_name),
            base_url=endpoint or "https://code.1c.ai",
            transport=transport,
            timeout=max(timeout, 300),  # агент может выполнять серверные инструменты
        )

    if adapter_name == "kimi_code":
        # Kimi Code — OpenAI-совместимый API подписки. Не путать с pay-as-you-go
        # Kimi Open Platform: ключи и базовые адреса этих сервисов не взаимозаменяемы.
        return OpenAICompatAdapter(
            base_url=endpoint or "https://api.kimi.ai/coding/v1",
            api_key=_require(env, "KIMI_CODE_API_KEY", adapter_name),
            transport=transport,
            timeout=max(timeout, 900),  # документированный потолок непотокового ответа
            reasoning_effort=reasoning_effort,
        )

    if adapter_name == "taotoken_coding":
        # TaoToken Coding — OpenAI-совместимый канал (api.taotoken.net/coding/v1),
        # ключ из TAOTOKEN_CODING_API_KEY. Отдельный адаптер, а не openai_compat,
        # потому что у канала своя переменная кред (AITUNNEL/Strata используют
        # OPENAI_COMPAT_API_KEY).
        return OpenAICompatAdapter(
            base_url=endpoint or "https://api.taotoken.net/coding/v1",
            api_key=_require(env, "TAOTOKEN_CODING_API_KEY", adapter_name),
            transport=transport,
            timeout=timeout,
            reasoning_effort=reasoning_effort,
        )

    raise AdapterConfigError(f"неизвестный адаптер {adapter_name!r}; есть: {ADAPTERS}")
