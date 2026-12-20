from __future__ import annotations

import argparse
import re

from rich.text import Text

from harness.bank import holdout, releases
from harness.cli.output import emit
from harness.cli.theme import ACCENT, DIM, GREEN, VIOLET, data_table, output
from harness.cli.ui import brand_title, console

RELEASE_STATES = {
    "collecting": "Наполняется",
    "fixed": "Завершён",
    "draft": "В разработке",
    "open": "Открыт",
}


def cmd_tasks(args: argparse.Namespace) -> int:

    from harness.bank.tasks import load_tasks

    defaults = releases.defaults()
    selected = args.release or defaults.default_release
    tasks = load_tasks(release=args.release)
    single = len({t.category for t in tasks}) == 1
    if args.json:
        emit(
            dict(
                tasks=[
                    dict(id=t.id, name=t.name, category=t.category, difficulty=t.difficulty)
                    for t in tasks
                ]
            ),
            True,
        )
        return 0
    brand_title(f"Банк задач · {selected}")
    for cat, title in (("A", "алгоритмика"), ("B", "платформа")):
        rows = sorted(
            (t for t in tasks if t.category == cat),
            key=lambda t: tuple(int(x) if x.isdigit() else x for x in re.split(r"(\d+)", t.id)),
        )
        if not rows:
            continue
        if not single:
            console.print(f"  [dim]категория {cat} · {title} · {len(rows)}[/dim]", highlight=False)
        grid = data_table(expand=True)
        grid.add_column("ID", style=ACCENT, no_wrap=True)
        grid.add_column("Задача", ratio=1)
        if console.width >= 54:
            grid.add_column("Сложность", style=DIM)
        for t in rows:
            name = Text(t.name)
            extra = []
            if console.width >= 54:
                extra.append(t.difficulty or "—")
            elif t.difficulty:
                name.append("\n" + t.difficulty, DIM)
            grid.add_row(t.id, name, *extra)
        output(console, grid)
        console.print()
    a = sum(t.category == "A" for t in tasks)
    breakdown = "" if single else f" (A: {a}, B: {len(tasks) - a})"
    console.print(
        f"  [dim]→ {selected} · всего {len(tasks)}{breakdown}[/dim]\n",
        highlight=False,
    )
    return 0


def cmd_releases(args: argparse.Namespace) -> int:
    from harness import PRISM

    default = releases.defaults().default_release
    items = [releases.manifest(PRISM, args.name)] if args.name else releases.registered()
    from harness.report.usage import published_usage

    items = [
        dict(item, usage=usage) if (usage := published_usage(item["id"])) else item
        for item in items
    ]
    if args.json:
        emit(dict(default_release=default, releases=items), True)
        return 0
    brand_title("Выпуски бенчмарка")
    for item in items:
        release = item["id"]
        head = Text(item["title"], "bold " + ACCENT)
        head.append(
            "  ·  " + RELEASE_STATES[item["status"]], VIOLET if item["status"] == "draft" else GREEN
        )
        if release == default:
            head.append("  ·  по умолчанию", DIM)
        output(console, head)
        output(console, Text(item["subtitle"]))
        opened = len(item["tasks"])
        counts = f"Открытых задач {opened}"
        if spec := item.get("holdout"):
            counts += f" / {item['open_target']}    Закрытых {spec['count']} / {spec['target']}"
        output(console, Text(counts, DIM))
        if usage := item.get("usage"):
            billing = usage["billing"]
            output(
                console,
                Text(
                    f"Биллинг {billing['provider']} на {billing['as_of']} · ≈ {billing['approx_tokens'] / 1e6:g} млн токенов",
                    DIM,
                ),
            )
            if saved := usage["saved"]:
                output(
                    console,
                    Text(
                        f"В ответах · {saved['tokens']:,} токенов ({saved['measured']}/{saved['attempts']}). С биллингом не суммировать.",
                        DIM,
                    ),
                )
        output(console, Text("prism tasks --release " + release, ACCENT))
        if args.name or not console.is_terminal:
            output(console, Text(item["description"]))
        console.print()
    return 0


def cmd_holdout(args: argparse.Namespace) -> int:
    from harness import PRISM
    from harness.bank.tasks import load_tasks

    data = releases.manifest(PRISM, args.release)
    spec = data.get("holdout")
    if not spec:
        raise ValueError("В этом выпуске нет holdout")
    if args.action == "freeze":
        holdout.freeze(args.release)
        data = releases.manifest(PRISM, args.release)
    if args.action == "verify":
        load_tasks(release=args.release, split="all")
        console.print("Оба манифеста и пакеты проверены")
    console.print(
        f"{args.release} · open {len(data['tasks'])}/{data['open_target']} · "
        f"holdout {spec['count']}/{spec['target']}"
    )
    if stamp := data.get("integrity"):
        console.print(f"Редакция {stamp['revision']} · {stamp['frozen_at']} · SHA-256")
        console.print(f"Открытые  {stamp['open_digest']}")
        console.print(f"Закрытые  {stamp['holdout_digest']}")
    else:
        console.print("Состав ещё не зафиксирован")
    return 0
