"""Срез биллинга и фактическое покрытие сохранённых генераций имеют разный охват."""

import json

from harness import PRISM
from harness.experiments.paths import generation_path


def published_usage(release, root=PRISM):
    directory = root / "results"
    path = directory / "usage" / f"{release}.json"
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    totals = dict(tokens=0, measured=0, attempts=0)
    for experiment in data["experiments"]:
        source = generation_path(directory, release, experiment)
        if not source.is_file():
            return dict(billing=data["billing"], saved=None)
        raw = json.loads(source.read_text(encoding="utf-8"))
        for pair in raw["task_results"]:
            for run in pair["runs"]:
                totals["attempts"] += 1
                tokens = sum(
                    run.get(key) or 0
                    for key in (
                        "tokens_input",
                        "tokens_output",
                        "context_tokens_input",
                        "context_tokens_output",
                    )
                )
                totals["tokens"] += tokens
                totals["measured"] += int(tokens > 0)
    return dict(billing=data["billing"], saved=totals)
