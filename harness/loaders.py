"""Загрузка конфигурации генерации и совместимость со старыми импортами."""

from __future__ import annotations

from pathlib import Path

from harness import PRISM as PRISM
from harness.bank.tags import TagDimension as TagDimension
from harness.bank.tags import TagsVocab as TagsVocab
from harness.bank.tags import load_tags_vocab as load_tags_vocab
from harness.bank.tasks import Task as Task
from harness.bank.tasks import TaskEvaluation as TaskEvaluation
from harness.bank.tasks import load_tasks as load_tasks
from harness.schemas.generation import Edition, Generation
from harness.schemas.generation import ModelAccess as ModelAccess
from harness.schemas.generation import ModelEntry as ModelEntry
from harness.schemas.profiles import COUNT_MODES as COUNT_MODES
from harness.schemas.profiles import ROWS_COUNT_MODES as ROWS_COUNT_MODES
from harness.schemas.profiles import TaskPerf as TaskPerf
from harness.schemas.profiles import TaskTests as TaskTests
from harness.schemas.releases import MetadataSearch as MetadataSearch
from harness.schemas.tasks import TaskAuthor as TaskAuthor
from harness.score.metrics import Acceptance as Acceptance
from harness.score.metrics import AxisSpec as AxisSpec
from harness.score.metrics import Constitution as Constitution
from harness.score.metrics import L1Axis as L1Axis
from harness.score.metrics import ProtocolL1 as ProtocolL1
from harness.score.metrics import Scoring as Scoring
from harness.score.metrics import ScoringRule as ScoringRule
from harness.score.metrics import load_constitution as load_constitution
from harness.score.metrics import load_error_taxonomy as load_error_taxonomy
from harness.score.metrics import load_protocol_l1 as load_protocol_l1
from harness.score.metrics import metric_path as metric_path
from harness.utils.yaml import read_yaml

# ── издание и генерация ──────────────────────────────────────────────────────


def load_edition(name: str, root: Path = PRISM) -> Edition:
    return Edition(**read_yaml(root / "editions" / f"{name}.yaml"))


def load_generation(root: Path = PRISM) -> Generation:
    return Generation(
        models=read_yaml(root / "generation" / "models.yaml")["models"],
        params=read_yaml(root / "generation" / "params.yaml")["defaults"],
        prompts=read_yaml(root / "generation" / "prompts.yaml")["system"],
    )
