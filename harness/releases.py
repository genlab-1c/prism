"""Загрузка и проверка манифестов PRISM."""

from __future__ import annotations

import re
from pathlib import Path

import yaml
from pydantic import ValidationError

from harness.loaders import PRISM, load_constitution, load_protocol_l1
from harness.release_schema import Contract, Family, PackageList, Release
from harness.release_schema import ReleaseDefaults as ReleaseDefaults


class _Loader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        mapping = super().construct_mapping(node, deep=deep)
        if len(node.value) != len(mapping):
            raise ValueError(f"Повтор ключа YAML в блоке со строки {node.start_mark.line + 1}")
        return mapping


def inside(root: Path, path: Path) -> Path:
    if root.resolve() not in path.resolve().parents:
        raise ValueError("Путь выходит за пределы выбранного хранилища")
    return path


def _file(root: Path, relative: Path) -> Path:
    path = root / relative
    if not path.is_file() or path.resolve() != root.resolve() / relative:
        raise ValueError(f"Файл не найден или содержит ссылку: {relative}")
    return path


def _read(root: Path, relative: Path, schema: type[Contract]):
    path = _file(root, relative)
    try:
        loader = _Loader(path.read_text(encoding="utf-8"))
        try:
            return schema.model_validate(loader.get_single_data())
        finally:
            loader.dispose()
    except ValidationError as exc:
        issues = "; ".join(
            f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in exc.errors()
        )
        raise ValueError(f"{relative}: {issues}") from exc
    except (ValueError, yaml.YAMLError) as exc:
        raise ValueError(f"{relative}: {exc}") from exc


def defaults(root: Path = PRISM) -> ReleaseDefaults:
    config = _read(root, Path("releases/config/defaults.yaml"), ReleaseDefaults)
    for key, name in config.model_dump().items():
        if not (root / "releases" / f"{name}.yaml").is_file():
            raise ValueError(f"defaults.yaml: {key} ссылается на неизвестный выпуск {name}")
    return config


def _release(root: Path, release: str, schema: type[PackageList]):
    if not isinstance(release, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", release):
        raise ValueError("Укажите корректный --release")
    data = _read(root, Path("releases") / f"{release}.yaml", schema)
    if data.id != release:
        raise ValueError(f"ID манифеста не совпадает с именем файла {release}.yaml")
    return data


def manifest(root: Path, release: str) -> dict:
    data = _release(root, release, Release)
    family = _read(root, Path("tasks") / data.family / "family.yaml", Family)
    if family.id != data.family:
        raise ValueError(f"Выпуск {release} несовместим с семейством {data.family}")
    # Оставляем исходную структуру для записи holdout.sha256 без добавления полей.
    return data.model_dump(exclude_unset=True)


def private_manifest(root: Path, public: dict) -> dict:
    data = _release(root, public["id"], PackageList)
    return {**data.model_dump(), "family": public["family"]}


def evaluation_for(release: str, root: Path = PRISM):
    """Конкретные правила выбранного банка, независимо от выпуска по умолчанию."""
    data = manifest(root, release)
    evaluation = data["evaluation"]
    try:
        version = evaluation.get("protocol_version")
        if not version:
            raise ValueError("версия не указана")
        protocol = load_protocol_l1(root, version=version)
    except ValueError as exc:
        raise ValueError(f"{release}: evaluation.protocol_version — {exc}") from exc
    try:
        version = evaluation.get("constitution_version")
        if not version:
            raise ValueError("версия не указана")
        constitution = load_constitution(root, version=version)
    except ValueError as exc:
        raise ValueError(f"{release}: evaluation.constitution_version — {exc}") from exc
    if set(protocol.axes) != set(constitution.axes):
        raise ValueError(f"{release}: оси протокола и конституции не совпадают")
    return constitution, protocol


def package_paths(root: Path, data: dict) -> list[Path]:
    paths = []
    for item in data["tasks"]:
        relative = Path(item)
        if (
            relative.parts[:2] != ("tasks", data["family"])
            or len(relative.parts) < 4
            or ".." in relative.parts
            or relative.as_posix() != item
        ):
            raise ValueError(f"Недопустимый путь пакета в выпуске {data['id']}: {item}")
        paths.append(_file(root, relative / "task.yaml"))
    return paths


def registered(root: Path = PRISM):
    paths = sorted((root / "releases").glob("*.yaml"))
    if not paths:
        raise ValueError("Нет манифестов выпусков")
    for path in paths:
        yield manifest(root, path.stem)
