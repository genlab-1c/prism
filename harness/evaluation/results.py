"""Выбор сохранённого результата без загрузки раннеров и CLI."""

import json
import re
from collections.abc import Iterable
from pathlib import Path

from harness.experiments.paths import generation_path, is_run, local, summaries


def record_release(record: dict, legacy: str) -> str:
    """Выпуск записи; архивные эксперименты A/B созданы до появления манифестов."""
    if record.get("release"):
        return record["release"]
    name = record.get("experiment_id") or record.get("experiment_name") or ""
    if record.get("category") in ("A", "B") or (
        isinstance(name, str) and re.match(r"^experiment_[AB]_", name)
    ):
        return legacy
    return ""


def _latest(
    paths: Iterable[Path],
    release: str,
    legacy: str,
    group_key: str,
    split: str,
    category: str | None,
) -> Path | None:
    """Вход отсортирован от новых файлов к старым. Демо допустимо только при отсутствии реальных попыток."""
    demo = None
    wrong_split = False
    for path in paths:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(record, dict) or record_release(record, legacy) != release:
            continue
        if category and record.get("category", category) != category:
            continue
        groups = record.get(group_key)
        if not isinstance(groups, list):
            continue
        models = {
            group["model_id"]
            for group in groups
            if isinstance(group, dict)
            and isinstance(group.get("model_id"), str)
            and group["model_id"]
            and isinstance(group.get("runs"), list)
            and group["runs"]
        }
        if not models:
            continue
        audit = record.get("audit", {})
        if not isinstance(audit, dict) or audit.get("split", "open") != split:
            wrong_split = True
            continue
        if any(not model.lower().startswith("mock") for model in models):
            return path
        if demo is None:
            demo = path
    if demo is None and wrong_split:
        raise ValueError(f"Нет подходящих результатов для --split {split}. Проверьте раздел банка")
    return demo


def latest_experiment(
    directory: Path, category: str, release: str, legacy: str, *, split: str = "open"
) -> Path | None:
    """Время генерации зафиксировано в имени файла. Дозапись не меняет порядок."""
    paths = sorted(
        (p for p in summaries(directory, release) if p.name.startswith(f"experiment_{category}_")),
        key=lambda p: p.name,
        reverse=True,
    )
    return _latest(paths, release, legacy, "task_results", split, category)


def auto_directory(directory: Path, release: str) -> Path:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", release):
        raise ValueError(f"Недопустимый ID выпуска: {release!r}")
    return directory / release


def auto_path(directory: Path, release: str, experiment: str) -> Path:
    if not experiment or Path(experiment).name != experiment:
        raise ValueError(f"Недопустимый ID эксперимента: {experiment!r}")
    target = auto_directory(directory, release)
    source = generation_path(directory.parent, release, experiment)
    if is_run(source):
        target = local(source.parent, Path("scores"))
    return target / f"{experiment}_auto_l1.json"


def auto_files(directory: Path, release: str, pattern: str):
    """Файлы выпуска и старого плоского каталога без повторов после миграции."""
    nested = auto_directory(directory, release)
    files = {p.name: p for base in (directory, nested) for p in base.glob(pattern) if p.is_file()}
    for source in summaries(directory.parent, release):
        if not is_run(source):
            continue
        path = auto_path(directory, release, source.stem)
        if path.match(pattern) and path.is_file():
            files[path.name] = path
    return files.values()


def latest_auto(
    directory: Path, category: str | None, release: str, legacy: str, *, split: str = "open"
) -> Path | None:
    """Для оценок важен момент последнего пересчёта, при равенстве — имя файла."""
    pattern = f"experiment_{category}_*_auto_l1.json" if category else "*_auto_l1.json"
    files = sorted(
        auto_files(directory, release, pattern),
        key=lambda p: (p.stat().st_mtime_ns, p.name),
        reverse=True,
    )
    return _latest(files, release, legacy, "tasks", split, category)
