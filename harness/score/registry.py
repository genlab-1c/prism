"""Доверенные исполнители L1. Конфигурация выбирает только известное имя."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

    from harness.bank.tasks import Task
    from harness.evaluation.orchestrate import Instruments
    from harness.score.metrics import Constitution, ProtocolL1

    Scorer = Callable[
        [Task, str, set[str], Constitution, ProtocolL1, Path, Instruments], tuple[dict, dict]
    ]


def _atomic(task, code, requested, constitution, protocol, work_dir, instr):
    # Проверка манифеста не требует загрузки раннеров и оркестратора.
    from harness.evaluation.orchestrate import score_atomic

    return score_atomic(task, code, requested, constitution, protocol, work_dir, instr)


_SCORERS: dict[str, Scorer] = {"atomic": _atomic}


def resolve_scorer(name: str) -> Scorer:
    if not isinstance(name, str) or name not in _SCORERS:
        raise ValueError(f"Не поддерживается исполнитель L1: {name!r}")
    return _SCORERS[name]
