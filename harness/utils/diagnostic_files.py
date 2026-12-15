"""Сегменты технической диагностики. Группировка по прогону и этапу."""

import json
import logging
import os
import re
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from harness.schemas.logging import EVENT_COMPONENT
from harness.utils.json_io import append_record, validate_journal

_PATTERN = re.compile(r"prism-\d{8}T\d{12}Z-[a-f0-9]{12}-[0-9]{6,}\.jsonl")
_FORMAT = "prism.diagnostics.v1"
_LEGACY = re.compile(r"\d{8}T\d{6}Z-(run|generate|resume)-[a-f0-9]{12}\.jsonl")


def _legacy_rows(folder, run_id, offsets):
    """До ротации короткий ID был только в записи run_ready одного запуска."""

    for path in folder.glob("*.jsonl"):
        if not _LEGACY.fullmatch(path.name) or path in offsets:
            continue
        try:
            with _open(path) as stream:
                rows = [json.loads(line) for line in stream if line.endswith(b"\n")]
        except (FileNotFoundError, ValueError):
            continue
        offsets[path] = True
        if not all(isinstance(row, dict) for row in rows):
            continue
        ids = [r.get("run_id") for r in rows if r.get("event") == "run_ready"]
        if ids != [run_id]:
            continue
        for row in rows:
            component = EVENT_COMPONENT.get(str(row.get("event")))
            if component:
                yield {**row, "component": component, "run_id": run_id}


def directory(root: Path) -> Path:
    folder = root.resolve() / "results" / "diagnostics"
    if folder.resolve() != folder:
        raise ValueError("Ссылка в пути диагностики")
    return folder


_GROUP = re.compile(r"[a-f0-9]{10}")
_LOG = re.compile(r"(generation|scoring|resume|audit|check)(?:\.(\d{6,}))?\.log")
_STAGES = {
    "generate": "generation",
    "run": "generation",
    "score": "scoring",
    "resume": "resume",
    "check": "check",
    "audit": "audit",
}


def _group(folder, name):
    if name not in ("system", "legacy") and not _GROUP.fullmatch(name):
        raise ValueError("Неверный ID прогона")
    path = folder / name
    if path.is_symlink():
        raise ValueError("Ссылка в пути диагностики")
    return path


@contextmanager
def _locked(folder):
    import fcntl

    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _records(stream, pretty):
    # Фиксируем границу только после закрывающей скобки внешнего объекта.
    parts = []
    while line := stream.readline():
        if not line.endswith(b"\n"):
            break
        if pretty and line == b"{\n":
            parts.clear()
        parts.append(line)
        if pretty and line != b"}\n":
            continue
        try:
            yield json.loads(b"".join(parts))
        except ValueError:
            yield None
        parts.clear()


def _segments(folder):
    return sorted(p for p in folder.glob("*.log") if _LOG.fullmatch(p.name))


def _flat(folder):
    return sorted(p for p in folder.glob("prism-*.jsonl") if _PATTERN.fullmatch(p.name))


def _open(path):
    validate_journal(path)
    return os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb")


def cleanup(folder, days):
    cutoff = time.time() - days * 86400
    for path in _segments(folder):
        try:
            if path.lstat().st_mtime >= cutoff:
                continue
            with _open(path) as stream:
                header = next(_records(stream, True), None)
                if (
                    isinstance(header, dict)
                    and header.get("format") == _FORMAT
                    and os.path.samestat(os.fstat(stream.fileno()), path.lstat())
                ):
                    path.unlink()
        except (OSError, ValueError):
            continue


class Segments:
    def __init__(self, root, policy):
        self.root = root
        self.days = policy.retention_days
        self.limit = policy.rotation_mb * 1024 * 1024
        self.session = uuid4().hex[:12]
        self.path = None

    def append(self, row):
        base = directory(self.root)
        folder = _group(base, row.get("run_id", "system"))
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.path is None:
            for group in base.iterdir():
                if (
                    (group.name == "system" or _GROUP.fullmatch(group.name))
                    and not group.is_symlink()
                    and group.is_dir()
                ):
                    with _locked(group):
                        cleanup(group, self.days)
        stage = _STAGES[row.get("command", "run")]
        if row.get("component") == "scoring" or row.get("stage") == "scoring":
            stage = "scoring"
        text = (
            json.dumps(
                {"format": _FORMAT, "session": self.session, **row}, ensure_ascii=False, indent=2
            )
            + "\n"
        )
        with _locked(folder):
            index = max(
                (
                    int(m[2] or 1)
                    for path in folder.glob(stage + "*.log")
                    if (m := _LOG.fullmatch(path.name)) and m[1] == stage
                ),
                default=1,
            )
            path = folder / (f"{stage}.{index:06d}.log" if index > 1 else f"{stage}.log")
            validate_journal(path)
            if path.exists() and path.stat().st_size + len(text.encode()) > self.limit:
                path = folder / f"{stage}.{index + 1:06d}.log"
            self.path = path
            append_record(path, text)


def read_records(root, run_id, offsets, level=None, component=None):
    """Смещение фиксируется только после полной строки, в том числе при фильтрации."""
    minimum = logging.getLevelNamesMapping()[level or "DEBUG"]
    folder = directory(root)
    sources = (folder, _group(folder, "legacy"))
    rows = [
        row
        for source in sources
        for row in _legacy_rows(source, run_id, offsets)
        if (not component or row["component"] == component)
        and logging.getLevelNamesMapping().get(str(row.get("level")), 0) >= minimum
    ]
    paths = _segments(_group(folder, run_id))
    for source in sources:
        paths.extend(_flat(source))
    for path in paths:
        try:
            with _open(path) as stream:
                stream.seek(offsets.get(path, 0))
                for row in _records(stream, path.suffix == ".log"):
                    offsets[path] = stream.tell()
                    if (
                        not isinstance(row, dict)
                        or row.get("format") != _FORMAT
                        or row.get("run_id") != run_id
                    ):
                        continue
                    if component and row.get("component") != component:
                        continue
                    if logging.getLevelNamesMapping().get(str(row.get("level")), 0) >= minimum:
                        rows.append(row)
        except FileNotFoundError:
            continue
    return sorted(rows, key=lambda row: str(row.get("at", "")))
