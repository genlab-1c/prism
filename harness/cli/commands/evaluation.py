from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from harness.cli import reports
from harness.cli.output import emit
from harness.cli.ui import (
    brand_title,
    console,
    print_status_sections,
    progress_bar,
)
from harness.evaluation import check, orchestrate
from harness.utils import diagnostics as diag


def _apply_runtime_flags(args: argparse.Namespace) -> None:
    """CLI-флаги исполнения → переменные окружения (флаг приоритетнее env).

    Параллелизм и выбор песочниц управляются через env (PRISM_CONCURRENCY/RUNNER/BSL);
    флаг просто выставляет соответствующий env, поэтому механизм исполнения остаётся один.
    """
    if getattr(args, "concurrency", None):
        os.environ["PRISM_CONCURRENCY"] = str(args.concurrency)
    if getattr(args, "runner", None):
        os.environ["PRISM_RUNNER"] = args.runner
    if getattr(args, "bsl", None):
        os.environ["PRISM_BSL"] = args.bsl


def cmd_score(args: argparse.Namespace) -> int:
    _apply_runtime_flags(args)
    if getattr(args, "json", False):
        from harness.experiments import registry

        with console.capture():
            paths = _score(args)
        results = []
        for path in paths:
            record = registry.read(path)
            item = dict(path=str(path), ranking=registry.ranking(record))
            if args.full:
                item["details"] = record["tasks"]
            results.append(item)
        emit(dict(results=results), True)
    else:
        _score(args)
    return 0


def _score(args):
    if args.experiment:
        paths = [args.experiment]
        if args.release:
            record = json.loads(args.experiment.read_text(encoding="utf-8"))
            if orchestrate.release_of(record) != args.release:
                raise SystemExit(f"эксперимент не относится к выпуску {args.release}")
    else:
        paths = list(orchestrate.newest_experiments(release=args.release).values())
        if not paths:
            raise SystemExit("Нет экспериментов выбранного выпуска — сначала prism generate")
        if args.task:
            wanted = set(args.task)
            selected = []
            for path in paths:
                record = json.loads(path.read_text(encoding="utf-8"))
                if any(row["task_id"] in wanted for row in record["task_results"]):
                    selected.append(path)
            paths = selected
            if not paths:
                raise SystemExit("В свежих экспериментах выпуска нет выбранных задач")
    if args.out and len(paths) != 1:
        raise SystemExit("Для нескольких категорий --out требует явного --experiment")
    written = []
    for i, path in enumerate(paths):
        if i:
            console.print()
        from harness.experiments.registry import short

        diag.bind(run_id=short(path.stem))
        diag.log.info("score_started")
        saved = reports.score_report(
            path,
            args.edition,
            args.out,
            full=args.full,
            model_keys=args.models,
            task_ids=args.task,
            machine=getattr(args, "json", False),
        )

        diag.log.info("score_saved")
        written.append(saved)
    return written


def cmd_leaderboard(args: argparse.Namespace) -> int:
    reports.leaderboard_report(
        args.experiment, full=args.full, release=args.release, machine=args.json
    )
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    _apply_runtime_flags(args)
    only = set(args.task) if args.task else None
    sections, ok = check.run_checks(
        only=only,
        category=args.category,
        release=args.release,
        static=args.static,
        controls=args.controls,
        progress=None if args.json else progress_bar,
    )
    fails = sum(st == "fail" for s in sections for st, _ in s["items"])
    report = diag.log.info if ok else diag.log.warning
    report(
        "check_finished" if ok else "validation_failed",
        extra={"count": sum(len(s["items"]) for s in sections), "failed": fails},
    )
    if args.json:
        emit(dict(sections=sections, ok=ok), True)
        return int(not ok)
    brand_title(
        "проверка контрольных решений"
        if args.controls
        else "статическая проверка пакетов"
        if args.static
        else "проверка целостности"
    )
    print_status_sections(sections)
    warns = sum(st == "warn" for s in sections for st, _ in s["items"])
    warn_tail = f"   [yellow]предупреждений: {warns}[/yellow]" if warns else ""
    if ok:
        console.print(f"  [dim]итог[/dim]   [green]● целостность в порядке[/green]{warn_tail}\n")
    else:
        console.print(f"  [dim]итог[/dim]   [red]● нарушений: {fails}[/red]{warn_tail}\n")
    return 0 if ok else 1


def cmd_audit(args: argparse.Namespace) -> int:
    from harness.evaluation import audit

    if args.experiment:
        from harness.experiments.registry import short

        diag.bind(run_id=short(Path(args.experiment).stem))
    sections, ok = audit.run_audit(
        release=args.release,
        category=args.category,
        experiment=Path(args.experiment) if args.experiment else None,
        auto=Path(args.auto) if args.auto else None,
        baseline=Path(args.baseline) if args.baseline else None,
    )
    failures = sum(status == "fail" for section in sections for status, _ in section["items"])
    report = diag.log.info if ok else diag.log.warning
    report("audit_completed" if ok else "audit_failed", extra={"failed": failures})
    if args.json:
        emit(dict(sections=sections, ok=ok), True)
    else:
        brand_title("аудит корпуса результатов")
        print_status_sections(sections)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(audit.to_markdown(sections), encoding="utf-8")
        if not args.json:
            console.print(f"  подробный отчёт: {out}\n", style="dim", highlight=False)
    if args.json:
        return int(not ok)
    fails = sum(st == "fail" for s in sections for st, _ in s["items"])
    warns = sum(st == "warn" for s in sections for st, _ in s["items"])
    warn_tail = f"   [yellow]внимание: {warns}[/yellow]" if warns else ""
    if ok:
        console.print(f"  [dim]итог[/dim]   [green]● корпус без нарушений[/green]{warn_tail}\n")
    else:
        console.print(f"  [dim]итог[/dim]   [red]● нарушений: {fails}[/red]{warn_tail}\n")
    return 0 if ok else 1
