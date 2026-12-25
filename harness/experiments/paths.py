"""Адреса локальных прогонов. Новые запуски, архив выпуска и прежняя плоская раскладка."""

import re
from pathlib import Path


def identifier(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", value):
        raise ValueError(f"Недопустимый ID: {value!r}")
    return value


def local(root: Path, relative: Path) -> Path:
    path = root / relative
    if path.resolve() != root.resolve() / relative or not path.resolve().is_relative_to(
        root.resolve()
    ):
        raise ValueError("Недопустимая ссылка в хранилище результатов")
    return path


def run_dir(root, release, name):
    return local(root, Path("runs") / identifier(release) / identifier(name))


def archive_dir(root, release):
    return local(root, Path("archive") / identifier(release))


def legacy_files(root, pattern, release=None):
    """Файлы старого формата. Один и тот же ID нельзя рассматривать дважды."""
    folders = [root]
    if release:
        folders.append(archive_dir(root, release))
    else:
        folders.extend((root / "archive").glob("*"))
    seen = set()
    for folder in folders:
        for path in folder.glob(pattern):
            if path.name in seen:
                raise ValueError(f"Неоднозначный ID эксперимента: {path.name}")
            seen.add(path.name)
            yield local(root, path.relative_to(root))


def is_run(summary):
    return summary.parent.name == summary.stem and summary.parent.parent.parent.name == "runs"


def generation_path(root, release, name):
    folder = find_directory(root, name, release)
    return local(root, (folder / f"{name}.json").relative_to(root))


def archived_input(root: Path, source: Path, legacy: str) -> Path:
    """Разрешаем старую ссылку из CLI только для отсутствующего JSON в корне results."""
    if (
        source.parent.resolve() == root.resolve()
        and source.match("experiment_*.json")
        and not source.is_symlink()
        and not source.exists()
    ):
        archived = local(archive_dir(root, legacy), Path(source.name))
        if archived.is_file():
            return archived
    return source


def summaries(root, release=None):
    yield from legacy_files(root, "experiment_*.json", release)
    pattern = f"{identifier(release) if release else '*'}/experiment_*/experiment_*.json"
    for path in (root / "runs").glob(pattern):
        if is_run(path):
            yield local(root, path.relative_to(root))


def find_directory(root, name, release=None):
    identifier(name)
    if release:
        runs = [run_dir(root, release, name)]
        archives = [archive_dir(root, release)]
    else:
        runs = (root / "runs").glob(f"*/{name}")
        archives = (root / "archive").glob("*")
    matches = [p for p in runs if p.is_dir()]
    for folder in (root, *archives):
        if (folder / f"{name}.json").exists() or (folder / f"{name}.parts").exists():
            matches.append(folder)
    if len(matches) > 1:
        raise ValueError("Неоднозначный ID эксперимента")
    return local(root, matches[0].relative_to(root)) if matches else root


def journal(summary, stage):
    folder = summary.parent
    if is_run(summary):
        folder = local(folder, Path("logs"))
    return folder / f"{summary.stem}.{stage}.jsonl"
