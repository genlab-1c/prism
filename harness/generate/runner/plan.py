"""План эксперимента и проверка совместимости при продолжении генерации."""

import hashlib
import json

from harness.bank import holdout
from harness.bank.tasks import Task
from harness.evaluation.protocol import snapshot

from .checkpoints import Checkpoints


def prepare_plan(
    tasks: list[Task],
    *,
    category: str,
    release: str | None,
    prompt: str,
    planned_runs: dict[str, int],
    repeat_reason: str | None,
    distractors: dict | None,
    resume: Checkpoints | None,
    route: dict | None,
) -> tuple[dict[str, str], dict]:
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
        audit.update(
            repeat_reason=repeat_reason,
            planned_runs=planned_runs,
            inclusion="all_planned_attempts",
            distractors=distractors,
        )
        if route is not None:
            audit["route"] = dict(route)
        audit["limits"] = tasks[0].metadata_search.model_dump()
        audit["system_prompt_sha256"] = hashlib.sha256(prompt.encode()).hexdigest()

    if resume:
        _check_resume(resume, category, release, task_hashes, audit)
    return task_hashes, audit


def _check_resume(
    files: Checkpoints, category: str, release: str | None, task_hashes: dict[str, str], audit: dict
) -> None:
    if not files.summary.exists():
        if audit or not files.parts.is_dir():
            raise ValueError("Нет манифеста эксперимента для resume")
        return
    saved = json.loads(files.summary.read_text(encoding="utf-8"))
    if not isinstance(saved, dict) or saved.get("experiment_name") != files.name:
        raise ValueError("resume: неверный манифест эксперимента")
    if saved.get("category") != category:
        raise ValueError("resume: категория не совпадает с исходным экспериментом")
    if saved.get("release", "") != (release or ""):
        raise ValueError("resume: выпуск не совпадает с исходным экспериментом")
    holdout.check_record(saved)
    prior_audit = saved.get("audit") or {}
    if audit:
        if prior_audit.get("route") != audit.get("route"):
            raise ValueError("resume: изменился маршрут или лимит поиска метаданных")
        if any(
            prior_audit.get(k) != audit[k]
            for k in (
                "generation",
                "scoring",
                "distractors",
                "holdout_sha256",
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
