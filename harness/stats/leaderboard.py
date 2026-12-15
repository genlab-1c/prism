"""Агрегация уже оценённых попыток. Единица рейтинга — попытка с измеренным Q."""

from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from itertools import combinations
from statistics import mean

from harness.score.acceptance import solved as is_solved

AXES = ("S", "M", "O", "P", "Q")


def display_score(value, digits=1):
    """Единое округление для таблиц. До вывода и сортировки точность сохраняется."""
    if value is None:
        return None
    return float(Decimal(str(value)).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP))


def measured_mean(values):
    values = [value for value in values if value is not None]
    return mean(values) if values else None


def axis_means(runs):
    """Средние отдельных осей задачи для профилей и статистики по задачам."""
    return {axis: measured_mean(r["scores"].get(axis) for r in runs) for axis in AXES}


def runs_by_task(groups):
    """Все попытки одной модели на задаче, включая разные каналы доступа."""
    tasks = defaultdict(list)
    for group in groups:
        tasks[group["task_id"]].extend(group["runs"])
    return tasks


def summarize_runs(runs):
    """Q берётся из результата L1. Усреднять столбцы SMOP вместо него нельзя."""
    eligible = [r for r in runs if r["scores"].get("Q") is not None]
    scores = axis_means(eligible)
    counts = {a: sum(r["scores"].get(a) is not None for r in eligible) for a in AXES}
    coverage = [(r.get("detail") or {}).get("coverage") or {} for r in runs]
    done = sum(c.get("measured", 0) for c in coverage)
    total = sum(c.get("applicable", 0) for c in coverage)
    solved = sum(is_solved(r["scores"]) for r in eligible)
    return {
        "scores": scores,
        "measured": counts,
        "axes_done": done,
        "axes_total": total,
        "coverage": done / total if total else None,
        "attempts": len(runs),
        "solved": solved,
        "rate": solved / len(runs) if runs else None,
    }


def groups_by_model(result):
    """Название модели сохраняется при смене канала доступа."""
    groups = defaultdict(list)
    for task in result["tasks"]:
        groups[task.get("model_name") or task["model_id"]].append(task)
    return groups


def model_summaries(result):
    return {
        name: summarize_runs([r for task in tasks for r in task["runs"]])
        for name, tasks in groups_by_model(result).items()
    }


def combined_summaries(results):
    """Общая сводка по всем попыткам категорий, включая модели с неполным покрытием."""
    return model_summaries({"tasks": [g for result in results if result for g in result["tasks"]]})


def model_ranks(summaries):
    """Места до округления. При равном Q сохраняем порядок входных данных."""
    measured = [name for name, row in summaries.items() if row["scores"]["Q"] is not None]
    ordered = sorted(measured, key=lambda name: summaries[name]["scores"]["Q"], reverse=True)
    return {name: index for index, name in enumerate(ordered, 1)}


def ranked_models(result: dict) -> list[tuple[str, dict, int]]:
    summaries = model_summaries(result)
    ranked = []
    for name in model_ranks(summaries):
        row = summaries[name]
        metrics = row["scores"] | {
            "cov": row["coverage"],
            "axes_done": row["axes_done"],
            "axes_total": row["axes_total"],
        }
        ranked.append((name, metrics, row["measured"]["Q"]))
    return ranked


def task_spread(runs):
    """Среднее абсолютное расхождение всех пар измеренных попыток одной задачи."""
    values = [r["scores"]["Q"] for r in runs if r["scores"].get("Q") is not None]
    return measured_mean(abs(x - y) for x, y in combinations(values, 2))


def stability(tasks):
    """У каждой задачи одинаковый вес в ΔQ, независимо от количества повторов."""
    outcomes = [0, 0, 0]
    repeated = [0, 0, 0]
    spreads = []
    for task in tasks:
        runs = [r for r in task["runs"] if r["scores"].get("Q") is not None]
        if not runs:
            continue
        solved = sum(is_solved(r["scores"]) for r in runs)
        group = 2 if not solved else 0 if solved == len(runs) else 1
        outcomes[group] += 1
        if len(runs) > 1:
            repeated[group] += 1
            spreads.append(task_spread(runs))
    return dict(tasks=outcomes, paired=repeated, pairs=sum(repeated), spread=measured_mean(spreads))
