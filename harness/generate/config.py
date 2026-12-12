"""Каналы доступа, модели, параметры генерации и издания."""

from pathlib import Path

from harness import PRISM
from harness.generate.catalog import CatalogIndex, compile_catalog
from harness.schemas.generation import Edition, Generation
from harness.utils.yaml import read_yaml


def load_edition(name: str, root: Path = PRISM) -> Edition:
    return Edition(**read_yaml(root / "editions" / f"{name}.yaml"))


def load_catalog(root: Path = PRISM):
    catalog = compile_catalog(
        **{
            key: read_yaml(root / "generation" / f"{key}.yaml")[key]
            for key in ("models", "providers", "routes")
        }
    )
    from harness.generate.adapters.registry import ADAPTER_REQUIRED_KEYS

    for key, entry in catalog.items():
        adapter = entry["access"]["adapter"]
        if adapter not in ADAPTER_REQUIRED_KEYS:
            raise ValueError(f"{key}: неизвестный адаптер {adapter}")
    CatalogIndex(catalog)
    return catalog


def load_generation(root: Path = PRISM) -> Generation:
    return Generation(
        models=load_catalog(root),
        params=read_yaml(root / "generation" / "params.yaml")["defaults"],
        prompts=read_yaml(root / "generation" / "prompts.yaml")["system"],
    )
