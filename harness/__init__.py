"""Харнесс PRISM."""

from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

PRISM = Path(__file__).resolve().parents[1]

try:
    __version__ = version("prism-bench")
except PackageNotFoundError:
    __version__ = "dev"
