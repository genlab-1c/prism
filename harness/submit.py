"""Упаковка результата прогона для шеринга (prism submit) и приём чужого (--verify/--apply).

Идея: оценки L1 несравнимы между разными версиями бенчмарка (другая метрика или другой
набор задач → другие числа). Поэтому к результату прикладывается compat_hash — отпечаток
ВЕРСИИ бенчмарка (конституция + протокол L1 + набор задач и их условия/проверки). Автор,
принимая пакет, сверяет отпечаток со своим репозиторием: совпал — можно вливать в
results/auto/ и пересобирать лидерборд (prism docs); не совпал — прогон на другой версии.

Транспорт намеренно простой: файл в results/submissions/, который прикладывают к PR или
присылают автору. Никакой серверной инфраструктуры.
"""

from __future__ import annotations

import json
from pathlib import Path

from harness.generate.hashing import compute_hash
from harness.loaders import PRISM, load_constitution, load_protocol_l1, load_tasks
from harness.orchestrate import newest_auto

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
)

try:
    from importlib.metadata import version as _pkg_version

    _VERSION = _pkg_version("prism-bench")
except Exception:  # noqa: BLE001
    _VERSION = "dev"


def benchmark_fingerprint() -> str:
    """Отпечаток версии бенчмарка: метрика + набор задач и их условия/проверки.

    Меняется, если поменялась конституция/протокол ИЛИ любой файл условия/проверок любой
    задачи, ИЛИ состав банка. Именно это делает оценки сравнимыми (или нет)."""
    const = load_constitution()
    proto = load_protocol_l1()
    parts = [f"constitution={const.version}", f"protocol={proto.version}"]
    for t in sorted(load_tasks(), key=lambda t: t.id):
        digests = []
        for fname in _TASK_FILES:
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


def build_submission(auto_path: Path | None = None, created: str = "") -> tuple[Path, dict]:
    """Собрать пакет из готовой авто-оценки L1 → results/submissions/<exp>_submission.json."""
    auto_path = auto_path or newest_auto()
    result = json.loads(auto_path.read_text(encoding="utf-8"))
    submission = {
        "schema_version": SCHEMA_VERSION,
        "prism_version": _VERSION,
        "created": created,
        "experiment_id": result["experiment_id"],
        "compat_hash": benchmark_fingerprint(),
        "versions": {
            "constitution": result.get("constitution_version"),
            "protocol": result.get("protocol_version"),
            "runner": result.get("runner"),
            "syntax_analyzer": result.get("syntax_analyzer"),
        },
        "models": _models_in(result),
        "result": result,
    }
    out = PRISM / "results" / "submissions" / f"{result['experiment_id']}_submission.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(submission, ensure_ascii=False, indent=2), encoding="utf-8")
    return out, submission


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


def verify_submission(path: Path, generations_path: Path | None = None) -> dict:
    """Сверить версию бенчмарка и, при наличии файла генераций, исходные ответы."""
    submission = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(submission, dict):
        raise ValueError("submission должен содержать объект JSON")
    verified_runs = None
    if generations_path is not None:
        generations = json.loads(generations_path.read_text(encoding="utf-8"))
        verified_runs = _verify_generations(submission, generations)
    current = benchmark_fingerprint()
    return {
        "compatible": submission.get("compat_hash") == current,
        "current_hash": current,
        "submission": submission,
        "verified_runs": verified_runs,
    }


def apply_submission(submission: dict) -> Path:
    """Положить оценку из пакета в results/auto/ (дальше лидерборд пересобирает prism docs)."""
    result = submission["result"]
    out = PRISM / "results" / "auto" / f"{result['experiment_id']}_auto_l1.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return out
