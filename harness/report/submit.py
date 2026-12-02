"""Обмен оценками L1. Совместимость с выпуском не подтверждает происхождение ответов."""

from __future__ import annotations

import json
from pathlib import Path

from harness import PRISM
from harness import __version__ as _VERSION
from harness.bank import holdout, releases
from harness.bank.tasks import load_tasks
from harness.evaluation.orchestrate import newest_auto
from harness.evaluation.protocol import snapshot
from harness.evaluation.results import auto_path as result_path
from harness.evaluation.results import record_release
from harness.evaluation.store import result_groups, save_result
from harness.generate.hashing import compute_hash
from harness.score.metrics import evaluation_for
from harness.score.quality import compute_q
from harness.utils.json_io import write_json_atomic

SCHEMA_VERSION = 1

# Файлы задачи, определяющие сравнимость прогона (условие + скрытые проверки).
# canonical.bsl НЕ входит: эталон — не то, что измеряется у кандидата.
# perf.yaml — тоже определение задачи: он задаёт метрику роста оси O (счётчик, p_opt, размеры),
# и его правка меняет баллы кандидатов так же, как правка тестов.
_TASK_FILES = (
    "task.yaml",
    "tests.yaml",
    "tests.bsl",
    "config_spec.yaml",
    "fixtures.yaml",
    "perf.yaml",
    "profiles/main.yaml",
)


def benchmark_fingerprint(release: str | None = None) -> str:
    """Отпечаток версии бенчмарка: метрика + набор задач и их условия/проверки.

    Меняется, если поменялась конституция/протокол ИЛИ любой файл условия/проверок любой
    задачи, ИЛИ состав банка. Именно это делает оценки сравнимыми (или нет)."""
    release = release or releases.defaults().legacy_release
    const, proto = evaluation_for(release)
    parts = [f"constitution={const.version}", f"protocol={proto.version}"]
    for t in sorted(load_tasks(release=release), key=lambda t: t.id):
        digests = []
        for fname in dict.fromkeys(
            (*_TASK_FILES, *(f"profiles/{name}.yaml" for name in sorted(t.scored_profiles)))
        ):
            p = t.dir / fname
            if p.exists():
                digests.append(
                    f"{fname}:{compute_hash(p.read_text(encoding='utf-8-sig'), normalize=False)}"
                )
        parts.append(f"{t.id}|" + ",".join(digests))
    return compute_hash("\n".join(parts), normalize=False)


def _models_in(result: dict) -> list[str]:
    seen: dict[str, None] = {}
    for t in result.get("tasks", []):
        seen.setdefault(t.get("model_name", t.get("model_id", "?")), None)
    return list(seen)


def _versions(result):
    return {
        "constitution": result.get("constitution_version"),
        "protocol": result.get("protocol_version"),
        "runner": result.get("runner"),
        "syntax_analyzer": result.get("syntax_analyzer"),
    }


def _check_groups(result, tasks, const):
    groups = result_groups(result["tasks"])
    name = result["experiment_id"]
    for (task_id, model_id), group in groups.items():
        task = tasks[task_id]
        if not model_id or not group.get("model_name"):
            raise ValueError("Не указана модель")
        if name.startswith(("experiment_A_", "experiment_B_")) and not name.startswith(
            f"experiment_{task.category}_"
        ):
            raise ValueError("Категория задачи не совпадает с экспериментом")
        for run in group["runs"]:
            if type(run["run_index"]) is not int or run["run_index"] < 0:
                raise ValueError("Некорректный номер попытки")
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


def _check_snapshot(result, tasks, release, proto):
    audit = result.get("audit")
    if audit:
        current = snapshot(tasks.values(), release, protocol=proto)
        if audit.get("generation_pinned") is False and "generation" not in audit:
            current.pop("generation", None)
        if not current or any(audit.get(k) != v for k, v in current.items()):
            raise ValueError("Снимок условий оценки не совпадает с выпуском")


def _validate_result(result, expected_release=None):
    if not isinstance(result, dict) or result.get("evaluator_id") != "auto_l1":
        raise ValueError("Для submit нужна оценка auto_l1")
    if holdout.current() != "open":
        raise ValueError("submit принимает только открытые задачи")
    name = result.get("experiment_id")
    if not isinstance(name, str) or not name or name in (".", ".."):
        raise ValueError("Некорректный experiment_id")
    release = record_release(result, releases.defaults().legacy_release)
    if not isinstance(release, str) or not release:
        raise ValueError("Не указан выпуск оценки")
    result_path(PRISM / "results" / "auto", release, name)
    if expected_release and expected_release != release:
        raise ValueError("Выпуск оценки не совпадает с --release")
    const, proto = evaluation_for(release)
    if (
        result.get("protocol_version") != proto.version
        or result.get("constitution_version") != const.version
    ):
        raise ValueError("Версии протокола или конституции не совпадают с выпуском")
    if not isinstance(result.get("tasks"), list) or not result["tasks"]:
        raise ValueError("Нет оценок задач")
    tasks = {t.id: t for t in load_tasks(release=release)}
    try:
        holdout.check_record(result)
        _check_groups(result, tasks, const)
        _check_snapshot(result, tasks, release, proto)
    except (AttributeError, KeyError, TypeError) as exc:
        raise ValueError("Неверная структура результата L1") from exc
    return release


def build_submission(
    auto_path: Path | None = None, created: str = "", *, release: str | None = None
) -> tuple[Path, dict]:
    """Собрать пакет из готовой оценки L1."""
    auto_path = auto_path or newest_auto(release=release)
    result = json.loads(auto_path.read_text(encoding="utf-8"))
    release = _validate_result(result, release)
    submission = {
        "schema_version": SCHEMA_VERSION,
        "prism_version": _VERSION,
        "created": created,
        "experiment_id": result["experiment_id"],
        "compat_hash": benchmark_fingerprint(release),
        "versions": _versions(result),
        "models": _models_in(result),
        "result": result,
    }
    out = PRISM / "results" / "submissions" / f"{result['experiment_id']}_submission.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    write_json_atomic(out, submission)
    return out, submission


def _verify(submission, release=None):
    if not isinstance(submission, dict) or submission.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("Неизвестная версия пакета submit")
    result = submission.get("result")
    release = _validate_result(result, release)
    if (
        submission.get("experiment_id") != result["experiment_id"]
        or submission.get("versions") != _versions(result)
        or submission.get("models") != _models_in(result)
    ):
        raise ValueError("Заголовок пакета не соответствует результату")
    current = benchmark_fingerprint(release)
    return {
        "compatible": submission.get("compat_hash") == current,
        "current_hash": current,
        "submission": submission,
    }


def verify_submission(path: Path, *, release: str | None = None) -> dict:
    """Сверить структуру, версию и отпечаток пакета."""
    return _verify(json.loads(path.read_text(encoding="utf-8")), release)


def apply_submission(submission: dict) -> Path:
    """Проверить и сохранить результат без перезаписи чужих прогонов."""
    if not _verify(submission)["compatible"]:
        raise ValueError("Отпечаток пакета не совпадает с выпуском")
    path, _ = save_result(submission["result"].copy(), import_only=True)
    return path
