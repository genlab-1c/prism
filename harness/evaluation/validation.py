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


def missing_measurements(run: dict, category: str) -> dict[str, str]:
    """Пропуски функционального прогона и синтаксиса, требующие разбора. Нагрузку проверяем отдельно."""
    missing = {}
    for axis in "SMP" if category == "B" else "SM":
        if run["scores"].get(axis) is not None:
            continue
        detail = run["detail"].get(axis) or {}
        code = detail.get("unmeasured")
        if code in ("not_requested", "generation_failed"):
            continue
        if axis == "P" and code in (
            "candidate_error",
            "no_entry",
            "crashed_before_tests",
            "query_never_parsed",
            "no_db_access",
        ):
            continue
        missing[axis] = code or detail.get("reason") or "нет причины"
    return missing


def profile_issues(run: dict) -> list[str]:
    """Проверить обязательные серии по сохранённому составу, включая архив без списка."""
    detail = run["detail"].get("O") or {}
    if "profiles" not in detail and "required_profiles" not in detail:
        return []
    profiles = detail.get("profiles") or {}
    if not isinstance(profiles, dict):
        return ["нет результатов профилей"]
    required = detail.get("required_profiles", list(profiles))
    if (
        not isinstance(required, list)
        or not all(isinstance(n, str) for n in required)
        or len(set(required)) != len(required)
    ):
        return ["некорректный список профилей"]
    names = set(required) | {"main"}
    issues = [f"{name}: лишний профиль" for name in sorted(profiles.keys() - names)]
    values = []
    for name in sorted(names):
        sample = profiles.get(name)
        if not isinstance(sample, dict):
            issues.append(f"{name}: отсутствует профиль")
            continue
        value = sample.get("score")
        if value is None:
            reason = sample.get("unmeasured") or sample.get("note") or "нет замера"
            size = sample.get("fail_size")
            issues.append(f"{name}: {reason}" + (f" (N={size})" if size is not None else ""))
        elif type(value) not in (int, float) or not 0 <= value <= 10:
            issues.append(f"{name}: некорректная оценка")
        else:
            values.append(value)
    if len(values) == len(names) and min(values) != run["scores"].get("O"):
        issues.append("O не совпадает с минимумом обязательных профилей")
    return issues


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
