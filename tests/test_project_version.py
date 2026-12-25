"""Проверка синхронизации версии продукта без привязки к версии банка."""

import tomllib

import yaml

from harness import PRISM
from tools.docs_metadata import on_config


def test_project_version_matches_lock_and_public_docs():
    project = tomllib.loads((PRISM / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    version = project["version"]
    packages = tomllib.loads((PRISM / "uv.lock").read_text(encoding="utf-8"))["package"]
    assert [p["version"] for p in packages if p["name"] == project["name"]] == [version]
    citation = yaml.safe_load((PRISM / "CITATION.cff").read_text(encoding="utf-8"))
    assert citation["version"] == version
    readme = (PRISM / "README.md").read_text(encoding="utf-8")
    assert f'badge/версия-{version}-success" alt="версия {version}"' in readme
    assert f"Версия {version}." in readme
    config = {"docs_dir": PRISM / "docs", "extra": {}}
    on_config(config)
    assert version in config["extra"]["docs_versions"]["cli"]
