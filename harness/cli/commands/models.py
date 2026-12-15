from __future__ import annotations

import argparse

from harness.cli.output import emit
from harness.cli.theme import output
from harness.cli.ui import brand_title, console


def cmd_doctor(args: argparse.Namespace) -> int:
    from harness.cli import preflight

    sections, verdict = preflight.doctor_sections(args.release)
    if args.json:
        emit(dict(sections=sections, verdict=verdict), True)
    else:
        preflight.render_doctor(sections, verdict)
    return 0


def cmd_ping(args: argparse.Namespace) -> int:
    from harness.cli import preflight
    from harness.generate.catalog import resolve_keys
    from harness.generate.config import load_generation

    keys = resolve_keys(load_generation().models, args.models, args.provider)
    results = preflight.ping_models(keys)
    preflight.render_ping(results)
    return 1 if any(r["status"] == "fail" for r in results) else 0


def cmd_providers(args):
    from harness.cli.theme import data_table
    from harness.generate.config import load_generation

    providers = {}
    for m in load_generation().models.values():
        p = providers.setdefault(
            m.provider, dict(key=m.provider, name=m.provider_name, hosting=m.hosting, models=0)
        )
        p["models"] += 1
    if args.json:
        emit(dict(providers=list(providers.values())), True)
    else:
        brand_title("Провайдеры")
        grid = data_table()
        for title in ("Ключ --provider", "Провайдер", "Размещение", "Моделей"):
            grid.add_column(title)
        for p in providers.values():
            grid.add_row(p["key"], p["name"], p["hosting"], str(p["models"]))
        output(console, grid)
        output(console, "Выбор канала  prism models --provider openrouter")
    return 0


def cmd_models(args: argparse.Namespace) -> int:
    from harness.cli.theme import data_table
    from harness.generate.config import load_generation

    entries = load_generation().models
    provider = args.provider
    if provider and not any(m.provider == provider for m in entries.values()):
        raise ValueError(f"Неизвестный провайдер {provider}. См. prism providers")
    query = (args.search or "").casefold()
    groups = {}
    for key, m in entries.items():
        if provider and m.provider != provider:
            continue
        if (
            query
            not in " ".join(
                (
                    key,
                    m.model_key,
                    m.name,
                    m.vendor,
                    m.provider,
                    m.provider_name,
                    m.api_id,
                    m.access.adapter,
                )
            ).casefold()
        ):
            continue
        row = groups.setdefault(
            m.model_key,
            dict(key=m.model_key, name=m.model_name, type=m.model_type, vendor=m.vendor, routes=[]),
        )
        row["routes"].append(
            dict(provider=m.provider, api_id=m.api_id, hosting=m.hosting, adapter=m.access.adapter)
        )
    if args.json:
        emit(dict(models=list(groups.values())), True)
    else:
        brand_title(f"Модели · {len(groups)}")
        grid = data_table(expand=True)
        for label in ("Ключ --models", "Модель", "Провайдеры --provider"):
            grid.add_column(label)
        for row in groups.values():
            grid.add_row(row["key"], row["name"], ", ".join(r["provider"] for r in row["routes"]))
        if groups:
            output(console, grid)
        else:
            output(console, "Совпадений нет")
        output(
            console, "Для нескольких каналов укажите --provider. Список каналов  prism providers"
        )
    return 0
