from __future__ import annotations

import argparse
from pathlib import Path

from harness.bank import holdout
from harness.cli.progress.generation import GenerationProgress
from harness.cli.ui import brand_title, console


def _log(message, style, dashboard):
    if dashboard is None or not dashboard.live or style != "green":
        console.print(message, style=style, markup=False, highlight=False)


def cmd_generate(args: argparse.Namespace) -> int:
    from harness.cli.commands.experiments import dispatch

    return dispatch(args)


def cmd_rebuild(args: argparse.Namespace) -> int:
    from harness.experiments.paths import find_directory
    from harness.generate.runner.engine import GenerationRunner

    name = args.experiment  # принимаем имя, путь к json или к .parts
    if name.endswith(".parts"):
        name = name[: -len(".parts")]
    elif name.endswith(".json"):
        name = name[: -len(".json")]
    name = Path(name).name  # отрезаем results/ при пути

    exp = GenerationRunner().rebuild_from_parts(name)
    brand_title("пересборка рулона из чекпойнтов")
    console.print(
        f"  [green]→ {find_directory(holdout.storage() / 'results', name) / exp.experiment_name}.json[/green]  "
        f"[dim]({exp.tasks_count} задач × {len(exp.models_used)} моделей · "
        f"пар {len(exp.task_results)} · токенов {exp.total_tokens})[/dim]",
        highlight=False,
    )
    console.print(f"  [dim]модели:[/dim] {', '.join(exp.models_used)}", highlight=False)
    return 0


def configured_runner(args, *, display=False):
    from harness.generate.runner.engine import GenerationRunner

    options = dict(
        concurrency=args.concurrency,
        max_cost=args.max_cost,
        retries=args.retries,
        verbose=display,
        progress_factory=GenerationProgress if display else None,
        log=_log if display else None,
    )
    provider = getattr(args, "openrouter_provider", None)
    metadata_limit = getattr(args, "metadata_max_tokens", None)
    if metadata_limit is not None and (metadata_limit < 1 or not provider):
        raise ValueError(
            "--metadata-max-tokens требует положительный лимит и --openrouter-provider"
        )
    if provider:
        from harness.generate.runner.openrouter_route import RoutedRunner

        runner = RoutedRunner(provider, metadata_max_tokens=metadata_limit, **options)
        if not args.models or any(
            key not in runner.models or runner.models[key].access.adapter != "openrouter"
            for key in args.models
        ):
            raise ValueError("--openrouter-provider требует явный список моделей OpenRouter")
        if display:
            console.print(f"  OpenRouter · {provider} · без fallback", markup=False)
        if display and metadata_limit:
            console.print(f"  Метаданные · до {metadata_limit} токенов на ответ")
    else:
        runner = GenerationRunner(**options)

    return runner
