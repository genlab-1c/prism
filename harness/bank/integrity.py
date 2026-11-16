"""Проверяемый состав выпуска. Открытая часть не требует доступа к закрытой."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

_EXTENSIONS = {".yaml", ".yml", ".bsl", ".json", ".xml"}


def _files(root: Path, paths: list[Path]) -> dict[str, str]:
    files = {}
    for task in paths:
        for path in task.parent.rglob("*"):
            if path.is_symlink():
                raise ValueError("Ссылка внутри пакета задач")
            if path.suffix.lower() in _EXTENSIONS and path.is_file():
                files[path.relative_to(root).as_posix()] = hashlib.sha256(
                    path.read_bytes()
                ).hexdigest()
    return files


def _digest(payload: list, salt: bytes = b"") -> str:
    data = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(salt + data.encode("ascii")).hexdigest()


def open_digest(root: Path, data: dict, paths: list[Path], revision: int, frozen_at: str) -> str:
    """Состав и параметры из манифеста. Изменение статуса и описания допустимо."""
    settings = {
        k: data.get(k) for k in ("family", "version", "category", "generation", "evaluation")
    }
    return _digest(["open", data["id"], revision, frozen_at, settings, _files(root, paths)])


def holdout_digest(root: Path, release: str, paths: list[Path], salt: bytes) -> str:
    if len(salt) != 32:
        raise ValueError("Повреждена соль holdout")
    return _digest(["holdout", release, _files(root, paths)], salt)


def verify_open(root: Path, data: dict, paths: list[Path]) -> None:
    if stamp := data.get("integrity"):
        actual = open_digest(root, data, paths, stamp["revision"], stamp["frozen_at"])
        if actual != stamp["open_digest"]:
            raise ValueError("Нарушена контрольная сумма открытых задач или условий выпуска")
