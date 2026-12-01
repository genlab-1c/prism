"""Каналы доступа, модели, параметры генерации и издания."""

from __future__ import annotations

from pathlib import Path

from harness import PRISM
from harness.schemas.generation import Edition, Generation
from harness.utils.yaml import read_yaml


def load_edition(name: str, root: Path = PRISM) -> Edition:
    return Edition(**read_yaml(root / "editions" / f"{name}.yaml"))


def load_generation(root: Path = PRISM) -> Generation:
    return Generation(
        models=read_yaml(root / "generation" / "models.yaml")["models"],
        params=read_yaml(root / "generation" / "params.yaml")["defaults"],
        prompts=read_yaml(root / "generation" / "prompts.yaml")["system"],
    )
