"""Чтение событий технологического журнала файловой 1С."""

from __future__ import annotations

import re
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path

from .assemble import CAND_CONTEXT

_HEAD = re.compile(r"^\d\d:\d\d\.\d+-\d+,([A-Za-z0-9_]+),")
_FIELD = re.compile(r",([\w:]+)=")
_WRITE = re.compile(
    r"\s*(?:INSERT(?:\s+INTO)?|UPDATE|DELETE\s+FROM)\s+"
    r"(?:Reference|Document|InfoRg|AccumRgT?|AccRgT?|AccntRgT?|Const|ChartOfAccounts|"
    r"ChartOfCharacteristicTypes|BusinessProcess|Task)\d+\b",
    re.I,
)


def events(path: Path) -> Iterator[tuple[str, str]]:
    """Context и текст запроса могут занимать несколько строк."""
    with path.open(encoding="utf-8-sig", errors="replace") as stream:
        name, lines = None, []
        for line in stream:
            head = _HEAD.match(line)
            if head:
                if name:
                    yield name, "".join(lines).rstrip("\n")
                name, lines = head[1], []
            if name:
                lines.append(line)
        if name:
            yield name, "".join(lines).rstrip("\n")


def fields(block: str) -> dict[str, str]:
    """Пропускаем запятые внутри строк и удвоенные кавычки журнала."""
    values = {}
    pos = 0
    while match := _FIELD.search(block, pos):
        start = match.end()
        quote = block[start : start + 1]
        if quote in ("'", '"'):
            start += 1
            pos = start
            while True:
                end = block.find(quote, pos)
                if end < 0:
                    return values
                pos = end + 1
                if not block.startswith(quote, pos):
                    break
                pos += 1
        else:
            end = block.find(",", start)
            if end < 0:
                end = len(block)
            pos = end
        values[match[1]] = block[start:end]
    return values


@lru_cache(maxsize=64)
def _frame(marker: str) -> re.Pattern:
    prefix = r"(?:ОбщийМодуль\.)?" if marker == CAND_CONTEXT else ""
    return re.compile(r"^[ \t]*" + prefix + re.escape(marker) + r"[ \t]*(?::|$)", re.M)


def belongs_to(context: str, marker: str) -> bool:
    return bool(_frame(marker).search(context))


def database_evidence(work_dir: Path, marker: str) -> tuple[bool | None, bool | None]:
    """Обращение и DML в контексте кандидата. DML не доказывает фиксацию транзакции."""
    seen = touched = has_sql = missing_sql = False
    try:
        for path in (work_dir / "techlog").rglob("*.log"):
            for name, block in events(path):
                if name not in ("SDBL", "TLOCK"):
                    continue
                seen = True
                if name != "SDBL":
                    continue
                data = fields(block)
                sql = data.get("Sdbl", "")
                has_sql |= bool(sql)
                if not belongs_to(data.get("Context", ""), marker):
                    continue
                touched = True
                missing_sql |= not sql
                if _WRITE.match(sql):
                    return True, True
    except OSError:
        return (True if touched else None), None
    return (touched if seen else None), (False if has_sql and not missing_sql else None)
