"""Реализации интерфейса поиска, доступные в этой версии харнесса."""

from harness.schemas.releases import Versioned

from .batch import BatchSpecProvider
from .batch_loader import BatchContextLoader
from .loader import AgenticContextLoader
from .spec_provider import SpecMetadataProvider

_STRATEGIES = {
    ("metadata-discovery-sequential", "1.0.0"): (AgenticContextLoader, SpecMetadataProvider),
    ("metadata-discovery-batch", "2.0.0"): (BatchContextLoader, BatchSpecProvider),
}


def strategy_for(strategy: Versioned):
    try:
        return _STRATEGIES[strategy.id, strategy.version]
    except KeyError:
        raise ValueError(f"Неизвестный интерфейс поиска {strategy.id} {strategy.version}") from None
