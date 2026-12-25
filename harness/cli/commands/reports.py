from __future__ import annotations

import argparse
from pathlib import Path

from harness.cli.ui import brand_title, console


def cmd_docs(args: argparse.Namespace) -> int:
    from harness.report import leaderboard_md

    if args.catalog:
        from harness.report import catalog

        console.print(str(catalog.write()), markup=False)
        return 0
    changed = leaderboard_md.write(args.release, all_releases=args.all_releases)
    for p in changed:
        console.print(f"→ {p.name} обновлён", style="green", highlight=False)
    console.print("  таблицы лидерборда обновлены", style="dim")
    return 0


def cmd_charts(args: argparse.Namespace) -> int:
    from harness.report import charts

    if not charts.check_matplotlib_available():
        console.print(
            "matplotlib не установлен. Поставьте группу графиков: uv sync --group charts",
            style="red",
        )
        return 1
    made = charts.generate(args.out, top=args.top)
    if not made:
        console.print("нет оценок в results/auto/ — сначала прогоните prism score", style="red")
        return 1
    for p in made:
        console.print(f"→ {p}", style="green", highlight=False)
    console.print(
        f"  {len(made)} файлов (SVG + PNG) — publication-quality графики SMOP", style="dim"
    )
    return 0


def cmd_submit(args: argparse.Namespace) -> int:
    try:
        return _submit(args)
    except (ValueError, FileNotFoundError) as exc:
        console.print(str(exc), markup=False)
        return 2


def _submit(args: argparse.Namespace) -> int:
    from datetime import datetime

    from harness import PRISM
    from harness.report import submit

    if args.generations and not args.verify:
        raise ValueError("--generations требует --verify")
    if args.apply and not args.verify:
        raise ValueError("--apply требует --verify")
    if args.verify and args.experiment:
        raise ValueError("Укажите либо --verify, либо --experiment")
    if args.verify:  # приём чужого пакета: сверка версии бенчмарка
        brand_title("проверка пакета")
        path = Path(args.verify)
        if not path.exists():  # допускаем короткое имя — ищем в results/submissions/
            alt = PRISM / "results" / "submissions" / path.name
            path = alt if alt.exists() else path
        if not path.exists():
            console.print(f"  [red]●[/red] пакет не найден: {args.verify}", highlight=False)
            subs = sorted((PRISM / "results" / "submissions").glob("*_submission.json"))
            if subs:
                console.print("  [dim]есть в results/submissions/:[/dim]", highlight=False)
                for s in subs:
                    console.print(f"    [dim]{s.name}[/dim]", highlight=False)
            console.print()
            return 1
        try:
            info = submit.verify_submission(path, args.generations, release=args.release)
        except (OSError, ValueError) as exc:
            console.print(f"Ошибка проверки: {exc}", markup=False)
            return 1
        if info["verified_runs"] is not None:
            console.print(f"Состав задач и хеши ответов совпали · прогонов {info['verified_runs']}")
        sub = info["submission"]
        if not info["compatible"]:
            console.print(
                "  [red]●[/red] несовместимо: прогон на другой версии бенчмарка — цифры несравнимы",
                highlight=False,
            )
            console.print(
                f"  [dim]пакет {str(sub.get('compat_hash', '?'))[:12]} ≠ "
                f"репо {info['current_hash'][:12]}[/dim]\n",
                highlight=False,
            )
            return 1
        console.print(
            "  [green]●[/green] совместимо с текущим репозиторием (compat_hash совпал)",
            highlight=False,
        )
        console.print(f"  [dim]моделей[/dim] {len(sub.get('models', []))}\n", highlight=False)
        if not sub["result"].get("audit"):
            console.print(
                "  В оценке нет снимка условий прогона. Проверена только совместимость пакета."
            )
        if args.apply:
            out = submit.apply_submission(sub)
            console.print(
                f"  [green]→ влито в {out.relative_to(PRISM)}[/green]  "
                f"[dim]пересоберите лидерборд: prism docs[/dim]\n",
                highlight=False,
            )
        else:
            console.print("  [dim]влить в results/auto/: повторите с --apply[/dim]\n")
        return 0

    brand_title("упаковка прогона")
    out, sub = submit.build_submission(
        args.experiment, created=datetime.now().isoformat(), release=args.release
    )
    console.print(f"  [green]→ {out.relative_to(PRISM)}[/green]", highlight=False)
    console.print(
        f"  [dim]compat_hash[/dim] {sub['compat_hash'][:12]}   "
        f"[dim]моделей[/dim] {len(sub['models'])}",
        highlight=False,
    )
    console.print(
        "  [dim]поделиться: приложите файл к PR или пришлите автору "
        "(он сверит: prism submit --verify)[/dim]\n",
        highlight=False,
    )
    return 0


def cmd_publish(args: argparse.Namespace) -> int:
    import json

    from harness.report.publish import publish

    try:
        payload = publish(
            args.experiment,
            dry_run=args.dry_run,
            replace_reason=args.replace_reason,
            collecting=args.collecting,
        )
    except (KeyError, TypeError, FileExistsError) as exc:
        raise ValueError(f"Проверьте исходные данные и путь экспорта. {exc}") from exc
    print(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False))
    return 0
