"""Адреса локальных прогонов. Архив выпуска и прежняя плоская раскладка."""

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


def generation_path(root, release, name):
    identifier(name)
    flat = root / f"{name}.json"
    archived = archive_dir(root, release) / flat.name
    if archived.exists() and flat.exists():
        raise ValueError("Неоднозначный ID эксперимента")
    path = archived if archived.is_file() else flat
    return local(root, path.relative_to(root))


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


def find_directory(root, name):
    identifier(name)
    matches = [
        folder
        for folder in (root, *(root / "archive").glob("*"))
        if (folder / f"{name}.json").exists() or (folder / f"{name}.parts").exists()
    ]
    if len(matches) > 1:
        raise ValueError("Неоднозначный ID эксперимента")
    return local(root, matches[0].relative_to(root)) if matches else root
