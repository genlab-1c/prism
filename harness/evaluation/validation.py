"""Проверки готовых оценок L1 для аудита, обмена и публикации."""

from harness.score.quality import compute_q

# Инфраструктурный отказ кат. B: статуса в detail нет, остаётся только текст причины.
INFRA_REASON = "исполнение не состоялось"


def infra_failed(rec: dict) -> bool:
    """Прогон не состоялся по инфраструктуре: статус или текст причины говорят об этом."""
    m = rec["detail"].get("M") or {}
    return m.get("status") in ("no_result", "infra_error") or INFRA_REASON in (
        m.get("reason") or ""
    )


def check_versions(result, const, proto):
    if (
        result.get("smop_profile", "atomic") != const.profile
        or result.get("scorer", "atomic") != proto.scorer
        or const.profile != proto.profile
        or result.get("protocol_version") != proto.version
        or result.get("constitution_version") != const.version
    ):
        raise ValueError("Версии протокола или конституции не совпадают с выпуском")


def check_scores(run, task, const):
    task_id = task.id
    scores = run["scores"]
    for axis in "SMOPQ":
        value = scores.get(axis)
        if value is not None and (type(value) not in (int, float) or not 0 <= value <= 10):
            raise ValueError(f"Некорректный балл {axis}")
    q = compute_q(
        scores,
        task.category,
        const,
        optimization_applicable=task.optimization_applicable,
    )
    if "Q" not in scores or scores["Q"] != q:
        raise ValueError(f"{task_id}: Q не соответствует баллам осей")
