"""Общие входы функционального и нагрузочного замеров 1С."""

from __future__ import annotations

import ast
import hashlib
from functools import lru_cache
from pathlib import Path

from harness.synthconfig import build_config
from harness.utils.yaml import read_yaml

from . import assemble


@lru_cache(maxsize=4)
def _source_digest(source: str) -> str:
    # XML сборщика содержит случайные UUID. Хешируем код без номеров строк,
    # комментариев и форматирования, чтобы повторная сборка давала тот же ключ.
    tree = ast.dump(ast.parse(source))
    return hashlib.sha256(tree.encode()).hexdigest()


def assembly_inputs(task_dir: Path, *, scale=None) -> tuple[str, str, str]:
    """Учитываем BSL именно для того размера базы, на котором выполняется замер."""
    path = task_dir / "fixtures.yaml"
    fixtures = read_yaml(path) if path.exists() else {}
    if scale is not None:
        fixtures = scale(fixtures)
    return (
        _source_digest(Path(assemble.__file__).read_text(encoding="utf-8-sig")),
        _source_digest(Path(build_config.__file__).read_text(encoding="utf-8-sig")),
        assemble.generate_fixtures_module(fixtures),
    )
