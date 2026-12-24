"""Типизированная загрузка ключей доступа к моделям — окружение + .env.

pydantic-settings подхватывает `.env` из корня репозитория АВТОМАТИЧЕСКИ: ручной
`set -a && source .env && set +a` больше не нужен. Приоритет источников (как у pydantic-
settings): переменные окружения > .env > пусто. Все поля опциональны — нужны лишь ключи
тех адаптеров, что реально гоняются (см. generation/models.yaml → access.adapter); чего
нет, то остаётся None и в окружение адаптера не попадает (понятная ошибка «нет KEY», а не
падение в сети).
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml
from dotenv import load_dotenv
from pydantic import ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from harness import PRISM
from harness.schemas.execution import Execution
from harness.schemas.logging import LoggingSettings
from harness.utils.yaml import read_yaml, validation_issues

# .env ищем рядом с репозиторием (harness/ → корень), а не от CWD — чтобы подхват
# работал из любого рабочего каталога.
_ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


_VARIABLES = {
    "generation": "PRISM_GENERATION_CONCURRENCY",
    "scoring": "PRISM_SCORE_CONCURRENCY",
    "validation": "PRISM_CHECK_CONCURRENCY",
}


def execution_settings(root: Path = PRISM) -> Execution:
    return _load_config(root / "config/execution.yaml", Execution)


def logging_settings(root: Path = PRISM) -> LoggingSettings:
    level = os.getenv("PRISM_LOG_LEVEL", "").strip().upper()
    return _load_config(root / "config/logging.yaml", LoggingSettings, level=level)


def _load_config(path: Path, schema, *, level=""):
    try:
        data = read_yaml(path)
        if level and isinstance(data, dict):
            data["level"] = level
        return schema.model_validate(data)
    except ValidationError as exc:
        raise ValueError(f"{path}: {validation_issues(exc)}") from None
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise ValueError(f"{path}: {exc}") from None


def worker_limit(config: Execution, stage: str, override: int | None = None) -> tuple[int, str]:
    """Приоритет CLI, профильная ENV, прежняя ENV оценки и проверки, затем YAML."""
    if override is not None:
        if type(override) is not int or override < 1:
            raise ValueError(f"{stage}: ожидается положительное число потоков")
        return override, "CLI"
    keys = [_VARIABLES[stage]]
    if stage != "generation":
        keys.append("PRISM_CONCURRENCY")
    for key in keys:
        raw = os.getenv(key, "").strip()
        if raw:
            if not raw.isdecimal() or int(raw) < 1:
                raise ValueError(f"{key}: ожидается целое число больше нуля")
            return int(raw), key
    return getattr(config.concurrency, stage), "config/execution.yaml"


def evaluation_workers(override: int | None = None) -> int:
    return worker_limit(execution_settings(), "scoring", override)[0]


def load_runtime_env() -> None:
    """Подгрузить .env в окружение процесса, не перетирая уже заданные переменные.

    Ключи моделей читает pydantic (класс Credentials), а рантайм-настройки —
    PRISM_RUNNER/PRISM_BSL/PRISM_CONCURRENCY/PRISM_ONEC_MEMORY/PRISM_ONEC_CPUS/PRISM_JAVA —
    код берёт «сырым» os.environ.get(...). Чтобы и они работали из .env (а не только как
    переменные оболочки), один раз подгружаем .env в os.environ на старте CLI. override=False
    сохраняет приоритет настоящего окружения над .env (как у pydantic-settings).
    """
    if _ENV_FILE.exists():
        load_dotenv(_ENV_FILE, override=False)


class Credentials(BaseSettings):
    """Ключи доступа к каналам генерации (имена полей = переменные окружения, регистронезависимо)."""

    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    openrouter_api_key: str | None = None
    openai_compat_api_key: str | None = None
    gigachat_auth_key: str | None = None
    gigachat_scope: str | None = None
    yandex_api_key: str | None = None
    yandex_folder_id: str | None = None
    onec_naparnik_api_key: str | None = None
    taotoken_coding_api_key: str | None = None
    kimi_code_api_key: str | None = None
    # Прокси по группам каналов (см. build_adapter): RU — отечественный (Yandex, GigaChat),
    # INTL — зарубежный (OpenRouter). Формат: http(s)://[user:pass@]host:port. Пусто — напрямую.
    prism_proxy_ru: str | None = None
    prism_proxy_intl: str | None = None

    def as_env(self) -> dict[str, str]:
        """Заданные ключи как {ИМЯ_В_ВЕРХНЕМ_РЕГИСТРЕ: значение} — формат, который ждёт build_adapter."""
        return {name.upper(): value for name, value in self.model_dump().items() if value}


@lru_cache(maxsize=1)
def credentials_env() -> dict[str, str]:
    """Ключи доступа из окружения/.env (читается один раз на процесс)."""
    return Credentials().as_env()
