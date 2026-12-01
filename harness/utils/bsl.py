"""Извлечение BSL и выбор точки входа без запуска платформы."""

import re

FENCE_RE = re.compile(r"```(?:[\wа-яА-Я+]+)?\s*\n(.*?)```", re.DOTALL)


def extract_code(response: str) -> str:
    """Код из ответа модели: первый ```-блок, иначе весь текст как есть."""
    m = FENCE_RE.search(response)
    return (m.group(1) if m else response).strip()


def select_entry_point(
    names: list[str], patterns: list[str], *, fallback: bool = True
) -> str | None:
    """Приоритет у паттерна, затем у порядка объявления. При необходимости используем первое имя."""
    for pattern in patterns:
        rx = re.compile(pattern, re.IGNORECASE)
        for name in names:
            if rx.fullmatch(name):
                return name
    return names[0] if fallback and names else None
