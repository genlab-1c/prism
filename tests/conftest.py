"""Общие предпосылки для всех тестов.

Главная — изоляция кэша замеров. Кэш хранит сырьё прогонов песочницы, и тест с подменённым
`subprocess` записал бы туда выдуманный ответ, который потом подставился бы в НАСТОЯЩИЙ
пересчёт. Поймано на живом примере: тест сохранил «код 152» и следующий тест получил его
вместо своего замера. Поэтому каждый тест работает со своим пустым кэшем.
"""

from __future__ import annotations

import pytest

from harness.execute import measure_cache


@pytest.fixture(autouse=True)
def isolated_measure_cache(tmp_path_factory, monkeypatch):
    monkeypatch.setattr(measure_cache, "CACHE_DIR", tmp_path_factory.mktemp("measure_cache"))


@pytest.fixture(autouse=True)
def isolated_diagnostics(tmp_path_factory, monkeypatch):
    """Даже CLI-тест без подмены хранилища не пишет в рабочую копию."""
    from harness.utils import diagnostic_files

    directory = diagnostic_files.directory
    base = tmp_path_factory.getbasetemp().resolve()
    sandbox = tmp_path_factory.mktemp("diagnostic-sandbox")

    def isolated(root):
        if not root.resolve().is_relative_to(base):
            root = sandbox / str(abs(hash(root.resolve())))
        return directory(root)

    monkeypatch.setattr(diagnostic_files, "directory", isolated)
