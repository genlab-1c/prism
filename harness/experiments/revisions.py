"""Неизменяемые снимки JSON. Идентификатор зависит от содержимого, а не времени файла."""

import hashlib
import json
from pathlib import Path

from harness.utils.json_io import write_json_atomic

from .paths import is_run, local


def check_manifest(source: Path, record: dict) -> None:
    """Сводка пополняется ответами, но не может менять исходный план."""
    if not is_run(source):
        return
    path = local(source.parent, Path("manifest.json"))
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("Не удалось прочитать манифест запуска") from None
    fields = ("experiment_name", "release", "category", "task_hashes", "prompt_profile")
    if (
        not isinstance(manifest, dict)
        or manifest.get("experiment_name") != source.stem
        or manifest.get("release") != source.parent.parent.name
        or any(record.get(field) != manifest.get(field) for field in fields)
        or not isinstance(manifest.get("audit"), dict)
        or not isinstance(record.get("audit"), dict)
        or _plan(manifest["audit"]) != _plan(record["audit"])
    ):
        raise ValueError("Сводка расходится с манифестом запуска")


def _plan(audit):
    return {k: v for k, v in audit.items() if k not in ("missing", "repeat_reason")}


def digest(record):
    data = json.dumps(
        record, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    )
    return hashlib.sha256(data.encode()).hexdigest()


def preserve(directory: Path, record: dict, filename: str) -> str:
    key = digest(record)
    target = local(directory, Path(key) / filename)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        if digest(json.loads(target.read_text(encoding="utf-8"))) != key:
            raise ValueError("Повреждена сохранённая редакция")
    else:
        write_json_atomic(target, record)
    return key
