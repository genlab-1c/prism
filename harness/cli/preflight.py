"""Предполётные проверки готовности (prism doctor / prism ping).

doctor — быстрый (секунды, без прогонов в 1С) ответ «всё ли у меня есть»: окружение,
инструменты осей, какие ключи моделей заданы. Сетевых вызовов не делает.

ping — наоборот, живой минимальный запрос к каждой модели: проверяет, что ключ рабочий
и канал отвечает. Тратит немного токенов (по одному короткому запросу на модель).

Логика отделена от печати: doctor_sections()/ping_models() возвращают данные (удобно
тестировать), render_*() печатают их в консоль.
"""

from __future__ import annotations

import os
import platform
import shutil

from rich.text import Text

from harness import __version__ as _VERSION
from harness.bank.conditions import load_conditions
from harness.bank.releases import defaults
from harness.cli.theme import ACCENT, DIM, data_table, output
from harness.cli.ui import STATUS_STYLE, brand_title, console, print_status_sections
from harness.evaluation.check import Item, Section, _check_instruments
from harness.execute.environment import activate
from harness.execute.onec import runner as onec
from harness.generate.adapters.registry import (
    ADAPTER_REQUIRED_KEYS,
    AdapterConfigError,
    build_adapter,
)
from harness.generate.config import load_generation
from harness.generate.types import ChatMessage
from harness.settings import credentials_env, execution_settings, logging_settings, worker_limit

# Короткий запрос пинга: минимум токенов, детерминированно.
_PING_PROMPT = "Ответь одним символом: 1"


# ── doctor ────────────────────────────────────────────────────────────────────


def _env_section() -> Section:
    items: list[Item] = [
        ("ok", f"Python {platform.python_version()} · PRISM {_VERSION}"),
    ]
    uv = shutil.which("uv")
    items.append(("ok", f"uv: {uv}") if uv else ("warn", "uv не найден в PATH — см. make setup"))
    return {"title": "Окружение", "items": items}


def _keys_section() -> tuple[Section, bool]:
    """Какие ключи моделей заданы (по каналам каталога). Возвращает (секция, есть_ли_рабочий_канал)."""
    env = credentials_env()
    gen = load_generation()
    by_adapter: dict[str, list[str]] = {}
    for key, m in gen.models.items():
        by_adapter.setdefault(m.access.adapter, []).append(key)

    items: list[Item] = []
    any_ready = False
    for adapter in sorted(by_adapter):
        models = ", ".join(sorted(by_adapter[adapter]))
        required = ADAPTER_REQUIRED_KEYS.get(adapter, [])
        if not required:
            items.append(("ok", f"{adapter}: ключ не требуется (локальный endpoint) — {models}"))
            any_ready = True
            continue
        missing = [k for k in required if k not in env]
        if not missing:
            items.append(("ok", f"{adapter}: {', '.join(required)} заданы → {models}"))
            any_ready = True
        else:
            items.append(("warn", f"{adapter}: нет {', '.join(missing)} → пропустятся: {models}"))
    if not items:
        items.append(("warn", "в каталоге нет моделей"))
    return {"title": "Ключи моделей (.env)", "items": items}, any_ready


def doctor_sections(release=None) -> tuple[list[Section], dict]:
    selected = release or defaults().default_release
    conditions = load_conditions(selected)
    profile = conditions.environment
    keys_section, gen_ready = _keys_section()
    verdict = {"generation": gen_ready, "release": selected, "profile": profile.id}
    items = []
    with activate(profile):
        for category in sorted(conditions.system):
            checks = _check_instruments({category})["items"]
            if category == "B":
                try:
                    facts = onec.verify_platform(profile)
                except ValueError as exc:
                    checks.append(("fail", str(exc)))
                else:
                    verdict["onec"] = facts
                    checks.append(("ok", f"Сборка 1С {facts['build']} проверена"))
            items.extend(checks)
            verdict[f"score_{category.lower()}"] = all(status == "ok" for status, _ in checks)
    tools = {"title": f"Инструменты · {selected} · {profile.id}", "items": items}
    config = execution_settings()
    execution = {}
    limits = []
    for stage, label in (
        ("generation", "Генерация"),
        ("scoring", "Оценка"),
        ("validation", "Проверка задач"),
    ):
        value, source = worker_limit(config, stage)
        execution[stage] = {"value": value, "source": source}
        limits.append(("ok", f"{label} · {value} · {source}"))
    execution["providers"] = {name: p.concurrency for name, p in config.providers.items()}
    for name, limit in execution["providers"].items():
        limits.append(("ok", f"Лимит канала {name} · {limit}"))
    container = {
        "cpus": os.getenv("PRISM_ONEC_CPUS") or None,
        "memory": os.getenv("PRISM_ONEC_MEMORY") or None,
    }
    execution["onec_functional"] = container
    for name, value in container.items():
        limits.append(
            ("ok", f"Контейнер функциональной проверки 1С · {name} · {value or 'не задано'}")
        )
    verdict["execution"] = execution
    diagnostics = logging_settings()
    from harness.bank import holdout
    from harness.utils.diagnostic_files import directory

    verdict["logging"] = diagnostics.model_dump()
    writable = False
    try:
        folder = directory(holdout.storage())
        while not folder.exists():
            folder = folder.parent
        writable = folder.is_dir() and os.access(folder, os.W_OK | os.X_OK)
    except (ValueError, RuntimeError, OSError):
        pass
    verdict["logging"]["writable"] = writable
    status = f"{diagnostics.level} · results/diagnostics/" if diagnostics.enabled else "отключён"
    warning = diagnostics.enabled and not writable
    if warning:
        status += " · каталог недоступен для записи"
    return [
        _env_section(),
        tools,
        keys_section,
        {"title": "Параллельность", "items": limits},
        {"title": "Технический журнал", "items": [("warn" if warning else "ok", status)]},
    ], verdict


def render_doctor(sections: list[Section], verdict: dict) -> None:
    brand_title("проверка готовности")
    print_status_sections(sections)

    def dot(ok: bool) -> str:
        return "[green]●[/green]" if ok else "[red]●[/red]"

    console.print(
        f"  [dim]готов[/dim]   "
        f"генерация {dot(verdict['generation'])}    "
        + "    ".join(
            f"оценка {key[-1].upper()} {dot(value)}"
            for key, value in verdict.items()
            if key.startswith("score_")
        )
        + "\n",
        highlight=False,
    )


# ── ping ──────────────────────────────────────────────────────────────────────


def ping_models(model_keys: list[str] | None = None) -> list[dict]:
    """Живой минимальный запрос к каждой модели. Тратит немного токенов.

    Возвращает список {key, name, adapter, status, detail}:
      ok   — модель ответила (detail — время);
      fail — ключ есть, но запрос не прошёл (detail — ошибка);
      skip — нет ключа канала (запрос не делался).
    """
    env = credentials_env()
    gen = load_generation()
    keys = [k for k in (model_keys or list(gen.models)) if k in gen.models]
    results: list[dict] = []
    for key in keys:
        m = gen.models[key]
        adapter_name = m.access.adapter
        base = {"key": key, "name": m.name, "adapter": adapter_name}
        missing = [k for k in ADAPTER_REQUIRED_KEYS.get(adapter_name, []) if k not in env]
        if missing:
            results.append({**base, "status": "skip", "detail": f"нет {', '.join(missing)}"})
            continue
        try:
            adapter = build_adapter(
                adapter_name,
                endpoint=m.access.endpoint,
                reasoning_effort=m.access.reasoning_effort,
                **({"env": {}} if m.hosting in ("local", "self-hosted") else {}),
            )
            out = adapter.chat(
                m.api_id or m.id, [ChatMessage.user(_PING_PROMPT)], temperature=0.0, max_tokens=8
            )
        except AdapterConfigError as e:
            results.append({**base, "status": "skip", "detail": str(e)})
            continue
        except Exception as e:  # noqa: BLE001 — любой сбой канала → fail, не падение команды
            results.append({**base, "status": "fail", "detail": str(e)[:120]})
            continue
        if out.success:
            results.append({**base, "status": "ok", "detail": f"{out.elapsed:.1f}s"})
        else:
            results.append({**base, "status": "fail", "detail": (out.error or "ошибка")[:120]})
    return results


def render_ping(results: list[dict]) -> None:
    brand_title("связь с моделями")
    grid = data_table(expand=True)
    grid.add_column(justify="center")  # статус-точка
    grid.add_column("Модель", style=ACCENT)
    grid.add_column("Канал", style=DIM)
    grid.add_column("Результат", ratio=1, overflow="fold")
    for r in results:
        glyph, style = STATUS_STYLE.get(r["status"], ("·", "dim"))
        grid.add_row(
            Text(glyph, style=style),
            Text(r["key"], style="bold"),
            Text(r["adapter"]),
            Text(r["detail"], style=style),
        )
    output(console, grid)

    n_ok = sum(r["status"] == "ok" for r in results)
    n_fail = sum(r["status"] == "fail" for r in results)
    n_skip = sum(r["status"] == "skip" for r in results)
    console.print(
        f"\n  [dim]итог[/dim]   [green]{n_ok} на связи[/green]   "
        f"[red]{n_fail} с ошибкой[/red]   [dim]{n_skip} пропущено[/dim]\n",
        highlight=False,
    )
