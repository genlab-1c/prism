"""Обмен оценками L1. Совместимость с выпуском не подтверждает происхождение ответов."""

from __future__ import annotations

import hashlib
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
from harness.evaluation.validation import check_scores, check_versions
from harness.generate.hashing import compute_hash
from harness.score.metrics import evaluation_for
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
    if const.profile != "atomic":
        parts.append(f"smop_profile={const.profile}")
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
        **({"smop_profile": result["smop_profile"]} if "smop_profile" in result else {}),
        **({"scorer": result["scorer"]} if "scorer" in result else {}),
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
            check_scores(run, task, const)


def _matching_files(saved, current, root):
    """Допускаем только отличия LF/CRLF в текстовых входах старых открытых пакетов."""
    if not isinstance(saved, dict) or saved.keys() != current.keys():
        return False
    # Пути берём исключительно из локального снимка, а не из присланного JSON.
    for name, digest in current.items():
        if saved[name] == digest:
            continue
        path = root / name
        if path.suffix not in {".py", ".yaml", ".yml", ".bsl"}:
            return False
        data = path.read_bytes()
        lf = data.replace(b"\r\n", b"\n")
        crlf = lf.replace(b"\n", b"\r\n")
        if data not in (lf, crlf) or b"\r" in lf:
            return False
        alternative = crlf if data == lf else lf
        if saved[name] != hashlib.sha256(alternative).hexdigest():
            return False
    return True


def _matches_input(key, saved, current, tasks):
    if saved == current:
        return True
    if key in {"generation", "scoring"}:
        return _matching_files(saved, current, PRISM)
    if key == "packages" and isinstance(saved, dict) and saved.keys() == current.keys():
        return all(
            _matching_files(saved[task_id], files, tasks[task_id].dir)
            for task_id, files in current.items()
        )
    return False


def _check_snapshot(result, tasks, release, proto):
    audit = result.get("audit")
    if audit:
        current = snapshot(tasks.values(), release, protocol=proto)
        if audit.get("generation_pinned") is False and "generation" not in audit:
            current.pop("generation", None)
        if not current or any(
            not _matches_input(k, audit.get(k), v, tasks) for k, v in current.items()
        ):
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
    check_versions(result, const, proto)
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


def _index_runs(tasks: object, source: str) -> dict[tuple[str, str, int], dict]:
    if not isinstance(tasks, list) or not tasks:
        raise ValueError(f"{source}: ожидается непустой список задач")

    pairs: set[tuple[str, str]] = set()
    indexed: dict[tuple[str, str, int], dict] = {}
    for task in tasks:
        if not isinstance(task, dict):
            raise ValueError(f"{source}: некорректная запись задачи")
        task_id, model_id = task.get("task_id"), task.get("model_id")
        if not all(isinstance(value, str) and value for value in (task_id, model_id)):
            raise ValueError(f"{source}: у задачи должны быть task_id и model_id")
        pair = (task_id, model_id)
        if pair in pairs:
            raise ValueError(f"{source}: повтор пары {task_id} / {model_id}")
        pairs.add(pair)
        runs = task.get("runs")
        if not isinstance(runs, list) or not runs:
            raise ValueError(f"{source}: нет прогонов для {task_id} / {model_id}")
        for run in runs:
            index = run.get("run_index") if isinstance(run, dict) else None
            if type(index) is not int or index < 0:
                raise ValueError(f"{source}: неверный run_index для {task_id} / {model_id}")
            key = (task_id, model_id, index)
            if key in indexed:
                raise ValueError(f"{source}: повтор прогона {task_id} / {model_id} / #{index}")
            indexed[key] = run
    return indexed


def _verify_generations(submission: dict, generations: object) -> int:
    result = submission.get("result")
    if not isinstance(result, dict) or not isinstance(generations, dict):
        raise ValueError("ожидаются оценка result в submission и объект генераций")
    exp_id = result.get("experiment_id")
    if (
        not isinstance(exp_id, str)
        or not exp_id
        or exp_id != submission.get("experiment_id")
        or exp_id != generations.get("experiment_name")
    ):
        raise ValueError("идентификаторы эксперимента в submission и файле генераций не совпадают")

    scored = _index_runs(result.get("tasks"), "submission")
    generated = _index_runs(generations.get("task_results"), "файл генераций")
    for source, missing in (
        ("файле генераций", scored.keys() - generated.keys()),
        ("submission", generated.keys() - scored.keys()),
    ):
        if missing:
            task_id, model_id, index = min(missing)
            raise ValueError(
                f"состав задач и прогонов различается: в {source} отсутствует "
                f"{task_id} / {model_id} / #{index} (всего отсутствует: {len(missing)})"
            )

    for (task_id, model_id, index), raw in generated.items():
        label = f"{task_id} / {model_id} / #{index}"
        response = raw.get("response")
        if not isinstance(response, str):
            raise ValueError(f"файл генераций: отсутствует текст ответа для {label}")
        # Генератор записывает хеш только для успешного непустого ответа.
        expected = compute_hash(response) if response and raw.get("success") is not False else None
        allowed = (expected,) if expected is not None else (None, "")
        if "response_hash" in raw and raw["response_hash"] not in allowed:
            raise ValueError(f"файл генераций: response_hash не совпадает с ответом для {label}")
        if scored[(task_id, model_id, index)].get("response_hash") not in allowed:
            raise ValueError(f"submission: response_hash не совпадает с ответом для {label}")
    return len(generated)


def verify_submission(
    path: Path, generations_path: Path | None = None, *, release: str | None = None
) -> dict:
    """Сверить структуру, версию и отпечаток пакета."""
    info = _verify(json.loads(path.read_text(encoding="utf-8")), release)
    info["verified_runs"] = None
    if generations_path is not None:
        info["verified_runs"] = _verify_generations(
            info["submission"], json.loads(generations_path.read_text(encoding="utf-8"))
        )
    return info


def apply_submission(submission: dict) -> Path:
    """Проверить и сохранить результат без перезаписи чужих прогонов."""
    if not _verify(submission)["compatible"]:
        raise ValueError("Отпечаток пакета не совпадает с выпуском")
    path, _ = save_result(submission["result"].copy(), import_only=True)
    return path
