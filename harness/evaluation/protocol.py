"""Версии входов и стадии проверки по протоколу выпуска."""

import hashlib
from pathlib import Path

from harness import PRISM
from harness.bank import holdout, releases
from harness.score import acceptance
from harness.score.metrics import evaluation_for, metric_path

# Общие входы загрузки банка. Статические проверки не участвуют в прогонах.
_BANK_INPUTS = (
    "harness/__init__.py",
    "harness/bank/__init__.py",
    "harness/bank/tasks.py",
    "harness/bank/tags.py",
    "harness/bank/task_yaml.py",
    "harness/schemas/tasks.py",
    "harness/schemas/generation.py",
    "harness/schemas/profiles.py",
    "harness/bank/holdout.py",
    "harness/bank/integrity.py",
    "harness/bank/releases.py",
    "harness/schemas/releases.py",
    "harness/utils/yaml.py",
)


def _hashes(root: Path, patterns):
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for pattern in patterns
        for p in sorted(root.glob(pattern))
        if p.is_file()
    }


def snapshot(tasks, release, *, protocol=None):
    manifest = releases.manifest(PRISM, release or releases.defaults().default_release)
    release = manifest["id"]
    evaluation = manifest["evaluation"]
    profile = evaluation.get("smop_profile", "atomic")
    if protocol is None:
        _, protocol = evaluation_for(release, PRISM)
    if protocol.profile != profile or protocol.version != evaluation["protocol_version"]:
        raise ValueError(f"{release}: протокол не соответствует профилю выпуска")
    if not evaluation["audit"]:
        return {}
    # После фиксации состав и условия проверяет паспорт при загрузке задач.
    # Открытие выпуска меняет даты и статус, сохраняя прежние условия.
    manifest_files = () if manifest.get("integrity") else (f"releases/{release}.yaml",)
    constitution_version = evaluation["constitution_version"]
    return {
        "smop_profile": profile,
        "scorer": protocol.scorer,
        "split": holdout.current(),
        "integrity": manifest.get("integrity"),
        "holdout_sha256": (manifest.get("integrity") or {}).get("holdout_digest")
        if holdout.current() != "open"
        else None,
        "packages": {t.id: _hashes(t.dir, ("**/*.yaml", "**/*.bsl")) for t in tasks},
        "generation": _hashes(
            PRISM,
            (
                # Выбранные модели и параметры фиксируются в audit.generation_routes.
                *releases.generation_files(PRISM, manifest["generation"]),
                f"environments/{manifest['evaluation']['environment_profile']}.yaml",
                "harness/bank/conditions.py",
                "harness/schemas/environment.py",
                *manifest_files,
                f"tasks/{manifest['family']}/family.yaml",
                "harness/generate/**/*.py",
                "harness/synthconfig/*.py",
                *_BANK_INPUTS,
            ),
        ),
        "scoring": _hashes(
            PRISM,
            (
                metric_path(PRISM, "l1", protocol.version, profile=profile)
                .relative_to(PRISM)
                .as_posix(),
                metric_path(PRISM, "constitution", constitution_version, profile=profile)
                .relative_to(PRISM)
                .as_posix(),
                "metrics/error_taxonomy.yaml",
                *manifest_files,
                "editions/core.yaml",
                "harness/score/*.py",
                "harness/generate/config.py",
                "harness/execute/**/*.py",
                f"environments/{manifest['evaluation']['environment_profile']}.yaml",
                "harness/schemas/environment.py",
                "harness/bank/conditions.py",
                "harness/evaluation/orchestrate.py",
                "harness/evaluation/store.py",
                "harness/stats/leaderboard.py",
                "harness/utils/bsl.py",
                "harness/evaluation/protocol.py",
                "harness/synthconfig/*.py",
                *_BANK_INPUTS,
            ),
        ),
        "accepted_min_o": protocol.acceptance.min_o,
    }


def scoring_snapshot(experiment, tasks, release, protocol):
    """Сверить закреплённые условия до запуска инструментов, включая состав заданий."""
    audit = snapshot(tasks, release, protocol=protocol)
    pinned = experiment.get("audit") or {}
    if not audit:
        if pinned:
            raise ValueError("Для закреплённого эксперимента отключён аудит выпуска")
        return {}
    audit["generation_pinned"] = bool(pinned)
    if not pinned:
        # Старые эксперименты не содержали снимка генерации.
        audit.pop("generation")
        return audit
    if pinned.get("holdout_sha256") != audit.get("holdout_sha256"):
        raise ValueError("Изменилась контрольная сумма holdout")
    if pinned.get("integrity") != audit.get("integrity"):
        raise ValueError("Изменилась редакция банка после генерации")
    packages = pinned.get("packages")
    used = {row["task_id"] for row in experiment["task_results"]}
    if not isinstance(packages, dict) or not used.issubset(packages):
        raise ValueError("В снимке генерации отсутствуют пакеты задач эксперимента")
    if pinned.get("scoring") != audit["scoring"] or any(
        key not in audit["packages"] or audit["packages"][key] != value
        for key, value in packages.items()
    ):
        raise ValueError("Версии задач или скорера изменились после генерации")
    if not isinstance(pinned.get("generation"), dict) or not pinned["generation"]:
        raise ValueError("Нет снимка условий генерации")
    audit["generation"] = pinned["generation"]
    return audit


def stages(run, *, min_o: int):
    s = run["scores"]
    d = run["detail"]
    m = d.get("M", {})
    return dict(
        compiled=d.get("S", {}).get("engine_parsed", s.get("S") == 10) is True,
        executed=m.get("status") == "ok" and m.get("total", 0) > 0,
        db=m.get("db_touched") is True,
        solved=acceptance.solved(s),
        accepted=acceptance.accepted(run, min_o=min_o),
    )


def summarize(groups, *, min_o: int):
    result = {}
    for group in groups:
        row = result.setdefault(
            group["model_id"],
            {
                "name": group["model_name"],
                "runs": 0,
                "measured": 0,
                "applicable": 0,
                "axis_n": dict.fromkeys("SMOP", 0),
            },
        )
        for run in group["runs"]:
            row["runs"] += 1
            for key, value in stages(run, min_o=min_o).items():
                row[key] = row.get(key, 0) + int(value)
            for axis in "SMOP":
                row["axis_n"][axis] += int(run["scores"].get(axis) is not None)
            cov = run["detail"].get("coverage", {})
            row["measured"] += cov.get("measured", 0)
            row["applicable"] += cov.get("applicable", 0)
    return result
