"""Контракты tests.yaml и perf.yaml, включая дополнительные профили."""

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

# Чем меряется рост в кат. B (perf.count). Числом обращений — ловит «N+1»; числом
# поднятых строк — ловит «подними всё и разберись в коде». См. score/optimization_b_exec.
ROWS_COUNT_MODES = frozenset({"rows", "reg_rows"})
COUNT_MODES = frozenset({"sdbl", "register"}) | ROWS_COUNT_MODES


class TaskTests(BaseModel):
    """tests.yaml задачи: скрытые кейсы оси M."""

    entry_point_patterns: list[str] = Field(default_factory=list)
    tests: list[dict]  # {args: [...], expected: ...}


class TaskPerf(BaseModel):
    """perf.yaml: данные исполнительной оценки O.

    Общее: sizes — лесенка размеров входа; p_opt — оптимальный показатель роста задачи
    (балл O — по ОТКЛОНЕНИЮ роста кандидата от p_opt); call — замерочный вызов кандидата.
    Категория A: gen — BSL, строит вход размера {n} (call с {entry}).
    Категория B: grow — спека роста БАЗЫ (harness/execute/onec/perf_run.scale_fixtures),
    count — что растёт: число обращений к СУБД (sdbl | register) или число поднятых
    строк (rows | reg_rows); call c {{ENTRY}}.
    """

    model_config = ConfigDict(extra="forbid")

    p_opt: float
    sizes: list[int]
    call: str
    gen: str | None = None  # A: BSL строит вход размера {n}
    grow: dict | None = None  # B: спека роста базы (композиция блоков)
    count: str = "sdbl"  # B: метрика роста (sdbl | register | rows | reg_rows)

    @field_validator("count")
    @classmethod
    def _known_count(cls, v: str) -> str:
        # Опечатка в count молча уехала бы в дефолт sdbl и тихо сменила смысл замера.
        if v not in COUNT_MODES:
            raise ValueError(f"perf.count: {v!r} — допустимо {sorted(COUNT_MODES)}")
        return v

    def validate_platform(self, *, document: str | None, min_sizes: int) -> None:
        """Общие требования к основному и дополнительным профилям B."""
        invoked = "{{ENTRY}}" in self.call or (
            document and re.search(r"\.(?:Записать|Write)\s*\(", self.call, re.IGNORECASE)
        )
        if self.grow is None or not invoked:
            raise ValueError("incomplete profile: нужны grow и вызов решения")
        if (
            len(self.sizes) < min_sizes
            or sorted(set(self.sizes)) != self.sizes
            or self.sizes[0] <= 0
        ):
            raise ValueError(f"sizes: минимум {min_sizes} возрастающих положительных размеров")
