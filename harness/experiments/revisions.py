"""Неизменяемые снимки JSON. Идентификатор зависит от содержимого, а не времени файла."""

import hashlib
import json
from pathlib import Path

from harness.utils.json_io import write_json_atomic

from .paths import local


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
