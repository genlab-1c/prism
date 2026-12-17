"""Пересборка эксперимента без обращений к моделям и изменения исходных попыток."""

from datetime import datetime

from harness.bank import holdout, releases
from harness.bank.tasks import load_tasks
from harness.experiments.revisions import check_manifest
from harness.schemas.generation import ModelEntry

from .checkpoints import Checkpoints, check_saved_attempts
from .plan import missing_attempts
from .results import ExperimentResult, TaskResult


def _protect_saved(previous: list[TaskResult], current: list[TaskResult]) -> None:
    groups = {(tr.task_id, tr.model_id): tr for tr in current}
    if len(groups) != len(current):
        raise ValueError("Повтор пары задачи и модели при пересборке")
    for old in previous:
        check_saved_attempts(old, groups.get((old.task_id, old.model_id)))


def rebuild(
    files: Checkpoints, models: dict[str, ModelEntry], category: str | None, *, write: bool
) -> ExperimentResult:
    if not files.parts.is_dir():
        raise FileNotFoundError(f"нет каталога чекпойнтов: {files.parts}")
    header = files.summary if files.summary.exists() else files.manifest
    if header:
        try:
            exp = ExperimentResult.model_validate_json(header.read_bytes())
        except (ValueError, OSError):
            raise ValueError("Не удалось прочитать манифест эксперимента") from None
        if exp.experiment_name != files.name or (category and category != exp.category):
            raise ValueError("Имя или категория не совпадает с манифестом эксперимента")
        check_manifest(files.summary, exp.model_dump())
    else:
        # В старых прогонах до первой сборки мог остаться только каталог .parts.
        exp = ExperimentResult(
            experiment_name=files.name,
            category=category or files.name.partition("_")[2].partition("_")[0],
            timestamp=datetime.now().isoformat(),
        )
    holdout.check_record(
        {"audit": exp.audit, "release": exp.release, "task_hashes": exp.task_hashes}
    )
    release = exp.release or releases.defaults().legacy_release
    bank = load_tasks(category=exp.category, release=release)
    tasks = {task.id: i for i, task in enumerate(bank)}
    keys = {key: i for i, key in enumerate(models)}
    plan = exp.audit.get("planned_runs")
    if plan is not None and (
        not isinstance(plan, dict)
        or not plan
        or not isinstance(exp.audit.get("packages"), dict)
        or not set(exp.audit["packages"]).issubset(tasks)
        or any(type(n) is not int or n < 1 for n in plan.values())
    ):
        raise ValueError("Повреждён план генерации")

    results = {}
    for path in files.parts.glob("*.json"):
        task, sep, key = path.stem.partition("__")
        if not sep:
            continue
        if task not in tasks or (
            plan is not None and (task not in exp.audit["packages"] or key not in plan)
        ):
            raise ValueError("Контрольная точка вне выбранного банка или плана")
        pair = files.load_part(task, key, model_id=models[key].id if key in models else None)
        if pair is None:
            raise ValueError("Контрольная точка исчезла при пересборке")
        if plan is not None and len(pair.runs) > plan[key]:
            raise ValueError("Число попыток превышает план генерации")
        if plan is not None and pair.route != exp.audit.get("generation_routes", {}).get(key, {}):
            raise ValueError("Маршрут контрольной точки расходится с планом")
        pair.calculate_aggregates()
        results[task, key] = pair

    if not results:
        raise ValueError("Нет контрольных точек для пересборки")
    ordered = sorted(results, key=lambda k: (tasks[k[0]], keys.get(k[1], len(keys)), k[1]))
    pairs = [results[k] for k in ordered]
    _protect_saved(exp.task_results, pairs)
    names = {key: results[task, key].model_name for task, key in ordered}
    exp.models_used = [names[k] for k in sorted(names, key=lambda k: (keys.get(k, len(keys)), k))]
    exp.task_results = pairs
    if plan is not None:
        exp.audit["missing"] = missing_attempts(exp.audit, results)
        exp.tasks_count = len(exp.audit["packages"])
        exp.runs_per_task = max(plan.values())
    else:
        exp.tasks_count = len({tr.task_id for tr in pairs})
        exp.runs_per_task = max(len(tr.runs) for tr in pairs)
    exp.calculate_totals()
    if write:
        files.save(exp)
    return exp
