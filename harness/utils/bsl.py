"""Выбор точки входа BSL без запуска платформы."""

import re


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
