"""Порядок блокировки и первого чтения остатков в одном файловом сеансе 1С."""

from __future__ import annotations

import re
from itertools import product
from pathlib import Path

from .techlog import belongs_to, events, fields

_LOCK = re.compile(r"AccumRg(\d+)\.DIMS Exclusive\b")
_REGISTER = re.compile(r"\bFROM\s+AccumRg(\d+)\b", re.I)
_REF = r"\d+:[0-9a-f]{32}\b"
_EQUAL = re.compile(rf"\b(Fld\d+)\s*=\s*({_REF})", re.I)
_IN = re.compile(rf"\b(Fld\d+)\s+IN\s*\(\s*({_REF}(?:\s*,\s*{_REF})*)\s*\)", re.I)


def _covers(locks: list[dict[str, str]], sql: str) -> bool | None:
    """Сверяем каждое сочетание измерений с отдельной строкой блокировки."""
    if not locks:
        return False
    if {} in locks:  # блокировка целого регистра
        return True
    dimensions: dict[str, set[str]] = {}
    for field, value in _EQUAL.findall(sql):
        dimensions.setdefault(field.lower(), set()).add(value.lower())
    for field, values in _IN.findall(sql):
        dimensions.setdefault(field.lower(), set()).update(
            v.strip().lower() for v in values.split(",")
        )
    if not dimensions or re.search(r"\bOR\b", sql, re.I):
        return None
    # Сверяем только явные отборы запроса. При чтении по складу после
    # записи движений платформа может блокировать пары склад + товар.
    # Товары, не указанные в отборе, журнал чтения подтвердить не может.
    usable = [
        {key: value for key, value in row.items() if key in dimensions}
        for row in locks
        if row.keys() & dimensions.keys()
    ]
    if not usable:
        return None
    for values in product(*dimensions.values()):
        read = dict(zip(dimensions, values, strict=True))
        if not any(row.items() <= read.items() for row in usable):
            return False if len(usable) == len(locks) else None
    return True


def lock_before_balance_read(work_dir: Path, candidate_marker: str) -> bool | None:
    """None — недостаточно свидетельств. Между разными процессами порядок неизвестен."""
    locks: dict[str, list[dict[str, str]]] = {}
    try:
        paths = sorted((work_dir / "techlog").rglob("*.log"))
        if len({path.parent for path in paths}) > 1:
            return None
        for path in paths:
            for name, block in events(path):
                if name not in ("TLOCK", "SDBL") or candidate_marker not in block:
                    continue
                data = fields(block)
                if not belongs_to(data.get("Context", ""), candidate_marker):
                    continue
                if name == "TLOCK":
                    value = data.get("Locks", "")
                    match = _LOCK.match(value)
                    if match:
                        for part in value[match.end() :].split(","):
                            row = {k.lower(): v.lower() for k, v in _EQUAL.findall(part)}
                            if part.strip() and not row:
                                return None
                            locks.setdefault(match[1], []).append(row)
                else:
                    sql = data.get("Sdbl", "")
                    if "Balance" not in sql or "SELECT" not in sql:
                        continue
                    registers = set(_REGISTER.findall(sql))
                    if len(registers) != 1:
                        return None
                    return _covers(locks.get(registers.pop(), []), sql)
    except OSError:
        return None
    return None
