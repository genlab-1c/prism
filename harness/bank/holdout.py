"""Разделы одного выпуска. Закрытые и смешанные прогоны живут вне публичного дерева."""

from __future__ import annotations

import os
import secrets
import tempfile
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock

import yaml

from harness import PRISM
from harness.bank import integrity, releases
from harness.bank.releases import inside as inside
from harness.utils.yaml import read_yaml

SPLITS = ("open", "holdout", "all")
# Раздел, кэш и временный каталог общие для всех рабочих потоков.
_active = "open"
_session_lock = RLock()


def current() -> str:
    return _active


def private_root(public: Path = PRISM) -> Path:
    value = os.getenv("PRISM_HOLDOUT_ROOT")
    if not value or not Path(value).is_absolute():
        raise ValueError("Для holdout укажите абсолютный PRISM_HOLDOUT_ROOT в .env")
    root = Path(value).resolve()
    public = public.resolve()
    if not root.is_dir() or root.is_relative_to(public) or public.is_relative_to(root):
        raise ValueError("PRISM_HOLDOUT_ROOT должен быть отдельным каталогом вне проекта")
    return root


def _local(root: Path, relative: Path) -> Path:
    path = inside(root, root / relative)
    if path.resolve() != root.resolve() / relative:
        raise ValueError(f"Ссылка в закрытом хранилище: {relative}")
    return path


def storage(public: Path = PRISM) -> Path:
    if current() == "open":
        return public
    root = private_root(public)
    return _local(root, Path("runs") / current())


def _salt(root: Path, release: str) -> bytes:
    key = _local(root, Path(".secrets") / release)
    if not key.is_file():
        raise ValueError("Отсутствует соль зафиксированного holdout")
    return key.read_bytes()


def private_paths(public: Path, data: dict) -> list[Path]:
    spec = data.get("holdout") or {}
    if not spec.get("count"):
        raise ValueError("В этом выпуске нет holdout")
    root = private_root(public)
    paths = releases.package_paths(root, releases.private_manifest(root, data))
    if len(paths) != spec["count"]:
        raise ValueError("Размер holdout расходится с манифестом выпуска")
    for path in paths:
        if any(f.is_symlink() for f in path.parent.rglob("*")):
            raise ValueError("Ссылка внутри пакета holdout")
        for name in ("canonical.bsl", "config_spec.yaml", "fixtures.yaml", "tests.bsl"):
            if not (path.parent / name).is_file():
                raise ValueError(f"Неполный пакет holdout. Нет {name}")
    if stamp := data.get("integrity"):
        actual = integrity.holdout_digest(root, data["id"], paths, _salt(root, data["id"]))
        if actual != stamp["holdout_digest"]:
            raise ValueError("Нарушена контрольная сумма holdout")
    elif _local(root, Path(".secrets") / data["id"]).exists():
        raise ValueError("Соль уже существует, но нет паспорта целостности. Проверьте манифест")
    return paths


def freeze(release: str, public: Path = PRISM) -> str:
    from harness.bank.tasks import load_tasks

    data = releases.manifest(public, release)
    load_tasks(root=public, release=release, split="all")
    spec = data["holdout"]
    if spec["count"] != spec["target"] or len(data["tasks"]) != data["open_target"]:
        raise ValueError("Состав выпуска ещё не полный. Фиксация отложена")
    if stamp := data.get("integrity"):
        return stamp["holdout_digest"]

    root = private_root(public)
    private = private_paths(public, data)
    opened = releases.package_paths(public, data)
    frozen_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    revision = 1
    salt = secrets.token_bytes(32)
    stamp = {
        "revision": revision,
        "frozen_at": frozen_at,
        "algorithm": "sha256",
        "open_digest": integrity.open_digest(public, data, opened, revision, frozen_at),
        "holdout_digest": integrity.holdout_digest(root, release, private, salt),
    }
    path = public / "releases" / f"{release}.yaml"
    # Сохраняем исходные комментарии и форматирование манифеста.
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        tmp = Path(folder) / path.name
        original = path.read_bytes()
        block = yaml.safe_dump({"integrity": stamp}, sort_keys=False)
        tmp.write_bytes(original + b"\n" + block.encode("utf-8"))
        if releases.manifest(public, release) != data or read_yaml(tmp) != {
            **data,
            "integrity": stamp,
        }:
            raise ValueError("Манифест изменился или не допускает добавления секции integrity")
        key = _local(root, Path(".secrets") / release)
        key.parent.mkdir(mode=0o700, exist_ok=True)
        try:
            fd = os.open(key, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError as exc:
            raise ValueError("Соль уже существует. Проверьте прежнюю фиксацию выпуска") from exc
        identity = os.fstat(fd)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(salt)
            if path.read_bytes() != original:
                raise ValueError("Манифест изменился во время фиксации")
            tmp.replace(path)
        except BaseException:
            # Снимаем только собственную незавершённую запись. Если паспорт уже
            # установлен или состояние неоднозначно, соль необходимо сохранить.
            if (
                tmp.exists()
                and path.read_bytes() == original
                and os.path.samestat(identity, key.lstat())
            ):
                key.unlink()
            raise
    return stamp["holdout_digest"]


def check_record(record: dict) -> None:
    audit = record.get("audit") or {}
    if audit.get("split", "open") != current():
        raise ValueError("Раздел эксперимента не совпадает с --split")
    if current() == "open":
        # Старые пилотные файлы ещё не имели audit.split.
        ids = set(audit.get("packages", {})) | set(record.get("task_hashes", {}))
        for field in ("tasks", "task_results"):
            ids.update(row.get("task_id", "") for row in record.get(field, []))
        if ids:
            from harness.bank.tasks import load_tasks

            release = record.get("release") or releases.defaults().legacy_release
            allowed = {t.id for t in load_tasks(release=release, split="open")}
            if ids - allowed:
                raise ValueError("В файле есть задачи вне открытого банка")


@contextmanager
def session(split: str):
    """CLI запускает один эксперимент за раз. Кэш общий для потоков этого процесса."""
    global _active
    if split not in SPLITS:
        raise ValueError("Неизвестный раздел")
    if not _session_lock.acquire(blocking=False):
        raise RuntimeError("Параллельные сеансы требуют отдельных процессов")
    try:
        if current() != "open" and split != current():
            raise ValueError("Нельзя сменить раздел внутри закрытого сеанса")
        if split == current():
            yield
            return
        from harness.execute import measure_cache

        base = _local(private_root(), Path("runs") / split)
        for directory in ("results", "results/auto", "results/.measure_cache", "work"):
            _local(base, Path(directory)).mkdir(mode=0o700, parents=True, exist_ok=True)
        bundle = _local(base, Path("results/artifacts.jsonl.gz"))
        previous = measure_cache.CACHE_DIR, measure_cache.BUNDLE, tempfile.tempdir
        try:
            measure_cache.CACHE_DIR = base / "results/.measure_cache"
            measure_cache.BUNDLE = bundle
            tempfile.tempdir = str(base / "work")
            _active = split
            yield
        finally:
            _active = "open"
            measure_cache.CACHE_DIR, measure_cache.BUNDLE, tempfile.tempdir = previous
    finally:
        _session_lock.release()
