"""План эксперимента и проверка совместимости при продолжении генерации."""

import hashlib
import json

from harness import PRISM
from harness.bank import holdout, releases
from harness.bank.tasks import Task
from harness.evaluation.protocol import snapshot
from harness.experiments.revisions import check_manifest
from harness.experiments.revisions import digest as fingerprint

from .checkpoints import Checkpoints
from .results import TaskResult


def prepare_plan(
    tasks: list[Task],
    *,
    category: str,
    release: str | None,
    prompt: str,
    prompt_profile: dict | None = None,
    planned_runs: dict[str, int],
    repeat_reason: str | None,
    distractors: dict | None,
    resume: Checkpoints | None,
    route: dict | None,
    generation_routes: dict | None = None,
) -> tuple[dict[str, str], dict, dict[tuple[str, str], TaskResult], str | None]:
    if not prompt.strip():
        raise ValueError(f"Пустой системный промпт категории {category}")
    task_hashes = {}
    for task in tasks:
        digest = hashlib.sha256()
        for name in ("task.yaml", "config_spec.yaml", "fixtures.yaml"):
            path = task.dir / name
            if path.exists():
                digest.update(name.encode())
                digest.update(path.read_bytes())
        task_hashes[task.id] = digest.hexdigest()

    audit = snapshot(tasks, release)
    if audit:
        if category == "B" and release and (PRISM / "releases" / f"{release}.yaml").is_file():
            data = releases.manifest(PRISM, release)
            if data["status"] == "collecting" or data.get("integrity"):
                audit["collection"] = {
                    "version": 1,
                    "settings": fingerprint(
                        {
                            "files": {
                                k: v
                                for k, v in audit["generation"].items()
                                if k != f"releases/{release}.yaml"
                            },
                            "generation": data["generation"],
                            "family": data["family"],
                            "version": data["version"],
                            "environment": data["evaluation"]["environment_profile"],
                        }
                    ),
                    "tasks": {
                        t.id: fingerprint(
                            {
                                "prompt": t.prompt,
                                "schema": audit["packages"][t.id].get("config_spec.yaml"),
                                "limits": t.metadata_search.model_dump(),
                                "open": t.dir.resolve().is_relative_to(PRISM.resolve()),
                            }
                        )
                        for t in tasks
                    },
                }
        audit.update(
            repeat_reason=repeat_reason,
            planned_runs=planned_runs,
            inclusion="all_planned_attempts",
            distractors=distractors,
        )
        if generation_routes:
            audit["generation_routes"] = generation_routes
        if route is not None:
            audit["route"] = dict(route)
        audit["limits"] = tasks[0].metadata_search.model_dump()
        audit["system_prompt_sha256"] = hashlib.sha256(prompt.encode()).hexdigest()

    previous, started_at = (
        _check_resume(resume, category, release, task_hashes, audit, prompt_profile)
        if resume
        else ({}, None)
    )
    return task_hashes, audit, previous, started_at


def _check_resume(
    files: Checkpoints,
    category: str,
    release: str | None,
    task_hashes: dict[str, str],
    audit: dict,
    prompt_profile: dict | None,
) -> tuple[dict[tuple[str, str], TaskResult], str | None]:
    if not files.summary.exists():
        if audit or not files.parts.is_dir():
            raise ValueError("Нет манифеста эксперимента для resume")
        return {}, None
    saved = json.loads(files.summary.read_text(encoding="utf-8"))
    if not isinstance(saved, dict) or saved.get("experiment_name") != files.name:
        raise ValueError("resume: неверный манифест эксперимента")
    check_manifest(files.summary, saved)
    if saved.get("category") != category:
        raise ValueError("resume: категория не совпадает с исходным экспериментом")
    if saved.get("release", "") != (release or ""):
        raise ValueError("resume: выпуск не совпадает с исходным экспериментом")
    holdout.check_record(saved)
    prior_audit = saved.get("audit") or {}
    if audit and prior_audit.get("route") != audit.get("route"):
        raise ValueError("resume: изменился маршрут или лимит поиска метаданных")
    if (saved.get("prompt_profile") or (prompt_profile or {}).get("trial_policy")) and saved.get(
        "prompt_profile"
    ) != prompt_profile:
        raise ValueError("resume: изменился протокол генерации или профиль промптов")
    if audit:
        if prior_audit.get("generation_routes") != audit.get("generation_routes"):
            raise ValueError("resume: изменился маршрут или параметры генерации")
        if any(
            prior_audit.get(k) != audit[k]
            for k in (
                "generation",
                "scoring",
                "distractors",
                "holdout_sha256",
                "integrity",
                "limits",
                "system_prompt_sha256",
            )
        ):
            raise ValueError("resume: изменился протокол или нет версии, начните новый эксперимент")
        if (
            set(prior_audit.get("packages", {})) != set(audit["packages"])
            or prior_audit.get("planned_runs") != audit["planned_runs"]
        ):
            raise ValueError("resume: изменился план генерации, создайте новый эксперимент")
        if prior_audit.get("collection") != audit.get("collection"):
            raise ValueError("resume: изменились закреплённые входы")
        if "parent" in prior_audit:
            audit["parent"] = prior_audit["parent"]
        if not audit["repeat_reason"]:
            audit["repeat_reason"] = prior_audit.get("repeat_reason")
        for tid, version in audit["packages"].items():
            if (
                tid in prior_audit.get("packages", {})
                and prior_audit.get("packages", {})[tid] != version
            ):
                raise ValueError(f"resume: изменился пакет {tid}")
    for task_id, digest in task_hashes.items():
        prior = saved.get("task_hashes", {}).get(task_id)
        if prior and prior != digest:
            raise ValueError(f"resume: изменились файлы задачи {task_id}")
    try:
        pairs = [TaskResult.model_validate(row) for row in saved.get("task_results", [])]
    except (ValueError, TypeError):
        raise ValueError("resume: повреждены результаты эксперимента") from None
    previous = {(pair.task_id, pair.model_id): pair for pair in pairs}
    if len(previous) != len(pairs):
        raise ValueError("resume: повтор пары задачи и модели")
    return previous, saved.get("timestamp")


def missing_attempts(audit: dict, results: dict[tuple[str, str], TaskResult]) -> list[dict]:
    """Полнота по исходному плану, включая пары без единого ответа."""
    missing = []
    for task in audit["packages"]:
        for key, count in audit["planned_runs"].items():
            pair = results.get((task, key))
            runs = pair.runs if pair else []
            for i in range(count):
                run = runs[i] if i < len(runs) else None
                if run and run.completed:
                    continue
                reason = (
                    "unresolved"
                    if run and run.outcome == "unresolved"
                    else "no_successful_response"
                )
                missing.append(dict(task=task, model=key, run_index=i, reason=reason))
    return missing
