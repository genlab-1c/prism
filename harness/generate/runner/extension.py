"""Дополнение завершённого плана в новом каталоге без повторной оплаты старых пар."""

from datetime import datetime
from pathlib import Path

from harness import PRISM
from harness.bank import holdout, releases
from harness.evaluation.store import _write_lock
from harness.experiments import registry
from harness.experiments.paths import is_run, local
from harness.experiments.revisions import check_manifest, digest
from harness.utils.json_io import write_json_atomic

from .checkpoints import Checkpoints
from .plan import missing_attempts, prepare_plan
from .results import ExperimentResult


def check_inputs(before, after):
    if not before or before.get("version") != 1 or not before.get("tasks"):
        raise ValueError("Нет закреплённых входов collecting у исходного запуска")
    if before["settings"] != after["settings"]:
        raise ValueError("Изменились условия генерации выпуска")
    for tid, value in before["tasks"].items():
        if after["tasks"].get(tid) != value:
            raise ValueError(f"Изменились входы или раздел задачи {tid}")


def pin_inputs(root, release, inputs):
    """Единая история входов для реальных полных прогонов в закрытой копии."""
    directory = local(root, Path("collection") / release)
    directory.mkdir(parents=True, exist_ok=True)
    with _write_lock(directory):
        path = local(directory, Path("inputs.json"))
        if path.exists():
            previous = registry.read(path)
            check_inputs(previous, inputs)
            if previous == inputs:
                return
        write_json_atomic(path, inputs)


def extend(source, runner, plan, *, preview):
    release = plan["release"]
    data = releases.manifest(PRISM, release)
    if (
        not is_run(source)
        or plan["category"] != "B"
        or data["status"] not in ("collecting", "open")
    ):
        raise ValueError("Дополнение доступно для запусков B в collecting и open")
    if holdout.current() == "holdout":
        raise ValueError("Дополняйте открытый или смешанный эксперимент")
    original = registry.read(source)
    check_manifest(source, original)
    holdout.check_record(original)
    if original["release"] != release or original["category"] != "B":
        raise ValueError("Другой выпуск или категория")
    prior = original["audit"]
    tasks, keys = runner._selection("B", plan["models"], None, release, plan["runs"])
    counts = {k: plan["runs"] or runner._runs_for(k) for k in keys}
    profile = runner._prompt_snapshot("B")
    hashes, audit, _, _ = prepare_plan(
        tasks,
        category="B",
        release=release,
        prompt=runner.prompts["B"],
        prompt_profile=profile,
        planned_runs=counts,
        repeat_reason=plan["repeat_reason"],
        distractors=runner.distractors,
        resume=None,
        route=runner.route_settings,
        generation_routes={k: runner._route(k) for k in keys if runner.models[k].model_key},
    )
    if original["prompt_profile"] != profile or any(
        prior.get(k) != audit.get(k)
        for k in (
            "planned_runs",
            "generation_routes",
            "route",
            "limits",
            "system_prompt_sha256",
            "distractors",
            "split",
            "inclusion",
        )
    ):
        raise ValueError("Изменился план, промпт или маршрут модели")
    check_inputs(prior.get("collection"), audit["collection"])
    old = set(prior["collection"]["tasks"])
    if old != set(prior["packages"]) or old != set(original["task_hashes"]):
        raise ValueError("Исходный план расходится с закреплёнными входами")
    if prior.get("integrity") and prior["integrity"] != audit.get("integrity"):
        raise ValueError("Изменилась зафиксированная редакция банка")
    parent = Checkpoints(source.parent, source.stem)
    saved = ExperimentResult.model_validate(original)
    pairs = {(r.task_id, r.model_id): r for r in saved.task_results}
    if (
        prior.get("missing")
        or len(pairs) != len(saved.task_results)
        or len(pairs) != len(old) * len(keys)
    ):
        raise ValueError("Сначала завершите исходный эксперимент через resume")
    ready = {}
    for tid in sorted(old):
        for key in keys:
            mid = runner.models[key].id
            pair = parent.load_part(tid, key, model_id=mid)
            if (
                not pair
                or pair != pairs.get((tid, mid))
                or pair.route != runner._pair_route(key)
                or len(pair.runs) != counts[key]
                or not all(r.completed for r in pair.runs)
            ):
                raise ValueError("Повреждённая или незавершённая пара в источнике")
            ready[tid, key] = pair
    added = sorted(set(hashes) - old)
    if not added and all(prior.get(k) == v for k, v in audit.items()):
        raise ValueError("Нет новых задач или изменений оценки")
    summary = dict(
        source=source.stem,
        added_tasks=added,
        reused_attempts=sum(len(p.runs) for p in ready.values()),
        new_attempts=len(added) * sum(counts.values()),
    )
    if preview:
        return summary
    root = registry.root()
    with _write_lock(source.parent):
        if registry.active(parent.parts) or registry.read(source) != original:
            raise ValueError("Источник изменился или занят")
        marker = local(source.parent, Path("extension.json"))
        if marker.exists():
            raise ValueError(
                "Уже создано продолжение. Используйте prism resume " + registry.read(marker)["id"]
            )
        now = datetime.now()
        files = Checkpoints.reserve(
            root, f"experiment_B_{release}_{now:%Y%m%d_%H%M%S}", release=release
        )
        audit["parent"] = {"experiment": source.stem, "sha256": digest(original)}
        audit["missing"] = missing_attempts(audit, ready)
        exp = ExperimentResult(
            experiment_name=files.name,
            release=release,
            category="B",
            timestamp=now.isoformat(),
            task_hashes=hashes,
            audit=audit,
            prompt_profile=profile,
            tasks_count=len(tasks),
            runs_per_task=max(counts.values()),
            models_used=[runner.models[k].name for k in keys],
        )
        write_json_atomic(files.manifest, {**exp.model_dump(), "edition": plan["edition"]})
        for (_, key), pair in ready.items():
            files.save_part(key, pair)
        exp.task_results = list(ready.values())
        exp.calculate_totals()
        write_json_atomic(files.parts / "plan", plan)
        files.save(exp)
        write_json_atomic(marker, {"id": registry.short(files.name), "experiment": files.name})
        return files.name
