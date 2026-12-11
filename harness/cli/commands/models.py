from __future__ import annotations

import argparse

from harness.cli.output import emit
from harness.cli.theme import output
from harness.cli.ui import brand_title, console


def cmd_doctor(args: argparse.Namespace) -> int:
    from harness.cli import preflight

    sections, verdict = preflight.doctor_sections()
    if args.json:
        emit(dict(sections=sections, verdict=verdict), True)
    else:
        preflight.render_doctor(sections, verdict)
    return 0


def cmd_ping(args: argparse.Namespace) -> int:
    from harness.cli import preflight
    from harness.generate.config import load_generation

    catalog = load_generation().models
    unknown = [k for k in (args.models or []) if k not in catalog]
    if unknown:
        raise ValueError("Нет моделей в каталоге: " + ", ".join(unknown) + ". См. prism models")
    results = preflight.ping_models(args.models)
    preflight.render_ping(results)
    return 1 if any(r["status"] == "fail" for r in results) else 0


def cmd_models(args: argparse.Namespace) -> int:
    from rich.text import Text

    from harness.cli.theme import ACCENT, DIM, GREEN, data_table
    from harness.generate.adapters.registry import ADAPTER_REQUIRED_KEYS
    from harness.generate.config import load_generation
    from harness.settings import credentials_env

    gen = load_generation()
    query = getattr(args, "search", None) or ""
    entries = [
        (k, m)
        for k, m in gen.models.items()
        if query.casefold() in " ".join((k, m.name, m.id, m.vendor, m.access.adapter)).casefold()
    ]
    if args.json:
        emit(
            dict(
                models=[
                    dict(key=k, name=m.name, vendor=m.vendor, adapter=m.access.adapter)
                    for k, m in entries
                ]
            ),
            True,
        )
        return 0
    env = credentials_env()
    brand_title(f"Модели · {len(entries)} из {len(gen.models)}")
    output(
        console, Text("● Ключ задан или не нужен    ○ Нет ключа    ·    Без запросов к API", DIM)
    )
    compact = console.width < 84
    grid = data_table(expand=True)
    grid.add_column("", width=1)
    grid.add_column("Ключ --models" if not compact else "Модель · ключ", ratio=2)
    if not compact:
        grid.add_column("Модель", ratio=3)
    grid.add_column("Поставщик / API", ratio=2)
    if not compact:
        grid.add_column("Опции", style=DIM)
    for key, m in entries:
        caps = m.capabilities or {}
        required = ADAPTER_REQUIRED_KEYS.get(m.access.adapter, [])
        missing = any(not env.get(k) for k in required)
        dot = Text("○" if missing else "●", DIM if missing else GREEN)
        flags = " · ".join(
            label
            for flag, label in (("supports_tools", "tools"), ("supports_seed", "seed"))
            if caps.get(flag)
        )
        label = Text(key, ACCENT)
        provider = Text(m.vendor)
        provider.append("\n" + m.access.adapter, DIM)
        if compact:
            label = Text(m.name, "bold")
            label.append("\n" + key, ACCENT)
            if flags:
                provider.append("\n" + flags, DIM)
            grid.add_row(dot, label, provider)
        else:
            grid.add_row(dot, label, Text(m.name), provider, flags or "—")
    if entries:
        output(console, grid)
    else:
        output(console, "Совпадений нет")
    output(console, Text("Поиск  prism models --search <текст>", DIM))
    output(console, Text("Проверка с запросом к API  prism ping --models <ключ>", DIM))
    return 0
