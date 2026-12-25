"""Публичные условия моделирования для страницы банка. Без заданий и запросов к API."""

import json
import sys

from harness import PRISM
from harness.bank import releases
from harness.bank.conditions import load_conditions
from harness.generate.context.registry import strategy_for
from harness.schemas.releases import GenerationParams


def generation_info(release: str) -> dict:
    manifest = releases.manifest(PRISM, release)
    c = load_conditions(release)
    params = releases.read_profile(PRISM, "params", c.params.model_dump(), GenerationParams)
    context = c.context
    if not context or not c.discovery:
        raise ValueError(f"{release}: нет профиля поиска метаданных")
    loader, provider = strategy_for(context.strategy)
    # Берём тот же набор объявлений, который харнесс передаёт модели.
    search = loader(
        None,
        provider({}),
        "",
        system_prompt=c.search,
        user_template=c.discovery.metadata_user,
        max_objects=context.limits.structures,
    )
    evaluation = manifest["evaluation"]
    return {
        "params": params.model_dump(),
        "code": {"id": c.prompts.id, "version": c.prompts.version, "system": c.system},
        "context": context.model_dump(),
        "search": c.search,
        "user": c.discovery.metadata_user,
        "tools": [tool["function"] for tool in search._tools()],
        "environment": c.environment.id,
        "platform": c.environment.platform.version,
        "constitution": evaluation["constitution_version"],
        "protocol": evaluation["protocol_version"],
    }


if __name__ == "__main__":
    print(json.dumps({r: generation_info(r) for r in sys.argv[1:]}, ensure_ascii=False))
