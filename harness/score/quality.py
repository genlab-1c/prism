"""Агрегация Q и мост «скорер издания → ось конституции».

Здесь вычисляется среднее по применимым осям конституции. Правила из YAML
загружает модуль harness.score.metrics.
"""

from __future__ import annotations

from harness.score.metrics import Constitution

# Имя скорера в издании → буква оси конституции
SCORER_TO_AXIS = {"syntax": "S", "meaning": "M", "optimization": "O", "platform": "P"}


def compute_q(
    scores: dict[str, float | None],
    category: str,
    constitution: Constitution,
    *,
    optimization_applicable: bool = True,
) -> float | None:
    """Q = среднее по ПРИМЕНИМЫМ осям (formula: mean_of_applicable).

    scores: {ось: балл | None}. None = ось не измерена (нет инструмента) —
    исключается из среднего вместе с неприменимыми к задаче осями.
    """
    assert constitution.q_formula == "mean_of_applicable", constitution.q_formula
    applicable = constitution.applicable_axes(
        category, optimization_applicable=optimization_applicable
    )
    measured = [scores[a] for a in applicable if scores.get(a) is not None]
    if not measured:
        return None
    return round(sum(measured) / len(measured), 2)


def coverage(
    scores: dict[str, float | None],
    category: str,
    constitution: Constitution,
    *,
    optimization_applicable: bool = True,
) -> tuple[int, int]:
    """Сколько осей реально измерено из применимых к задаче: (измерено, применимо).

    Зачем отдельным числом. Q усредняет только измеренные оси, поэтому выпадение оси
    его ПОДНИМАЕТ: запись с S=8 и M=0 даёт 4.0, если O и P не измерены, против 2.67
    при дополнительном измеренном нуле. Сравнивать такую запись с полностью измеренной по одному Q
    нельзя — сравниваются разные вещи. Охват держит это различие на виду вместо того,
    чтобы прятать его подставным нулём в неизмеренную ось.
    """
    applicable = constitution.applicable_axes(
        category, optimization_applicable=optimization_applicable
    )
    return sum(1 for a in applicable if scores.get(a) is not None), len(applicable)
