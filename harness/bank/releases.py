"""Загрузка и проверка манифестов PRISM."""

from __future__ import annotations

import re
from pathlib import Path

import yaml
from pydantic import BaseModel, ValidationError

from harness import PRISM
from harness.schemas.releases import ContextProfile, Family, PackageList, ProfileRef, Release
from harness.schemas.releases import ReleaseDefaults as ReleaseDefaults
from harness.utils.yaml import read_yaml, validation_issues


def inside(root: Path, path: Path) -> Path:
    if root.resolve() not in path.resolve().parents:
        raise ValueError("Путь выходит за пределы выбранного хранилища")
    return path


def _file(root: Path, relative: Path) -> Path:
    path = root / relative
    if not path.is_file() or path.resolve() != root.resolve() / relative:
        raise ValueError(f"Файл не найден или содержит ссылку: {relative}")
    return path


def read_contract(root: Path, relative: Path, schema: type[BaseModel]):
    path = _file(root, relative)
    try:
        return schema.model_validate(read_yaml(path))
    except ValidationError as exc:
        raise ValueError(f"{relative}: {validation_issues(exc)}") from exc
    except (ValueError, yaml.YAMLError) as exc:
        raise ValueError(f"{relative}: {exc}") from exc


def defaults(root: Path = PRISM) -> ReleaseDefaults:
    config = read_contract(root, Path("releases/config/defaults.yaml"), ReleaseDefaults)
    for key, name in config.model_dump().items():
        if not (root / "releases" / f"{name}.yaml").is_file():
            raise ValueError(f"defaults.yaml: {key} ссылается на неизвестный выпуск {name}")
    return config


def _release(root: Path, release: str, schema: type[PackageList]):
    if not isinstance(release, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", release):
        raise ValueError("Укажите корректный --release")
    data = read_contract(root, Path("releases") / f"{release}.yaml", schema)
    if data.id != release:
        raise ValueError(f"ID манифеста не совпадает с именем файла {release}.yaml")
    return data


def manifest(root: Path, release: str) -> dict:
    data = _release(root, release, Release)
    family = read_contract(root, Path("tasks") / data.family / "family.yaml", Family)
    if family.id != data.family:
        raise ValueError(f"Выпуск {release} несовместим с семейством {data.family}")
    # Оставляем исходную структуру для фиксации состава без добавления полей.
    return data.model_dump(exclude_unset=True)


def profile_path(folder: str, ref: dict) -> Path:
    key = ProfileRef.model_validate(ref)
    return Path("generation") / folder / key.profile / f"{key.version}.yaml"


def read_profile(root: Path, folder: str, ref: dict, schema: type[BaseModel]):
    path = profile_path(folder, ref)
    profile = read_contract(root, path, schema)
    if (profile.id, profile.version) != (ref["profile"], ref["version"]):
        raise ValueError(f"{path}: ID или версия профиля не совпадает с манифестом")
    return profile


def context_profile(root: Path, generation: dict) -> ContextProfile | None:
    if ref := generation.get("context"):
        return read_profile(root, "context", ref, ContextProfile)
    return None


def generation_files(root: Path, generation: dict):
    yield profile_path("prompts/code", generation["prompts"]).as_posix()
    yield profile_path("params", generation["params"]).as_posix()
    if context := context_profile(root, generation):
        yield profile_path("context", generation["context"]).as_posix()
        yield profile_path("prompts/discovery", context.prompt.model_dump()).as_posix()


def private_manifest(root: Path, public: dict) -> dict:
    data = _release(root, public["id"], PackageList)
    return {**data.model_dump(), "family": public["family"]}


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
