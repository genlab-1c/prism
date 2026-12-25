"""Атомарная запись JSON и архивов результатов."""

import json
import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile


@contextmanager
def atomic_output(path: Path) -> Iterator[Path]:
    """У каждого писателя свой файл в том же каталоге. Читатель видит целую версию."""
    with NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False) as stream:
        tmp = Path(stream.name)
    try:
        yield tmp
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def write_json_atomic(path: Path, data: object, *, indent: int | None = 2) -> None:
    with atomic_output(path) as tmp, tmp.open("w", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=indent)


def _check_file(info: os.stat_result) -> None:
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("Недопустимый файл журнала")


def validate_journal(path: Path) -> None:
    """Отказ до первого запроса. При записи проверяем и открытый дескриптор."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    _check_file(info)


def append_jsonl(path: Path, row: object) -> None:
    """Дописывает событие только в обычный файл без ссылок. Блокировку держит журнал."""
    append_record(path, json.dumps(row, ensure_ascii=False) + "\n")


def append_record(path: Path, line: str) -> None:
    """Дописывает готовую запись под внешней блокировкой."""
    validate_journal(path)
    flags = os.O_APPEND | os.O_CREAT | os.O_WRONLY
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as stream:
        _check_file(os.fstat(fd))
        stream.write(line)
