"""Совместимость со скриптами, импортирующими загрузчики PRISM-1.0.

Внутри харнесса используем harness.bank, harness.generate.config и harness.score.metrics.
"""

from harness import PRISM
from harness.bank.tags import TagDimension, TagsVocab, load_tags_vocab
from harness.bank.tasks import Task, TaskEvaluation, load_tasks
from harness.generate.config import load_edition, load_generation
from harness.schemas.generation import Edition, Generation, ModelAccess, ModelEntry
from harness.schemas.profiles import COUNT_MODES, ROWS_COUNT_MODES, TaskPerf, TaskTests
from harness.schemas.releases import MetadataSearch
from harness.schemas.tasks import TaskAuthor
from harness.score.metrics import (
    Acceptance,
    AxisSpec,
    Constitution,
    L1Axis,
    ProtocolL1,
    Scoring,
    ScoringRule,
    load_constitution,
    load_error_taxonomy,
    load_protocol_l1,
    metric_path,
)
from harness.utils.yaml import read_yaml

__all__ = [
    "Acceptance",
    "AxisSpec",
    "COUNT_MODES",
    "Constitution",
    "Edition",
    "Generation",
    "L1Axis",
    "MetadataSearch",
    "ModelAccess",
    "ModelEntry",
    "PRISM",
    "ProtocolL1",
    "ROWS_COUNT_MODES",
    "Scoring",
    "ScoringRule",
    "TagDimension",
    "TagsVocab",
    "Task",
    "TaskAuthor",
    "TaskEvaluation",
    "TaskPerf",
    "TaskTests",
    "load_constitution",
    "load_edition",
    "load_error_taxonomy",
    "load_generation",
    "load_protocol_l1",
    "load_tags_vocab",
    "load_tasks",
    "metric_path",
    "read_yaml",
]
