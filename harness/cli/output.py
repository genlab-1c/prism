"""Вывод результатов команд и поток событий JSON Lines."""

import json
from datetime import datetime

STATES = {
    "running": "Выполняется",
    "stopping": "Останавливается",
    "completed": "Завершён",
    "generated": "Ответы сохранены, без оценки",
    "partially_scored": "Оценён частично",
    "incomplete": "Не завершён",
}


def _no_solution(row):
    return {
        "refused": "отказ модели",
        "token_limit": "лимит исчерпан без кода",
        "unresolved": "требуется разбор исхода",
    }.get(row.get("outcome"), "нет ответа")


def emit(data, machine, *, pretty=False):
    if machine:
        print(
            json.dumps(
                {"schema_version": 1, **data},
                ensure_ascii=False,
                default=str,
                indent=2 if pretty else None,
            ),
            flush=True,
        )
        return
    from harness.cli.ui import console

    if "experiments" in data or "generation" in data:
        rows = data.get("experiments", [data])
        if not rows:
            console.print("  Нет экспериментов")
        for r in rows:
            g = r["generation"]
            state = STATES.get(r["status"], r["status"])
            console.print(
                f"  {r['id']}  {r['release']} · {r['category']}   {state}\n"
                f"    Ответы {g['completed']}/{g['total']}   SMOP {r['evaluation']['completed']}/{g['total']}   "
                f"{r['usage']['tokens']:,} ток.   ≈ {r['usage']['cost_rub']:.4f} ₽",
                markup=False,
            )
        if "routing" in data:
            route = data["routing"]
            console.print(
                f"  {route.get('gateway', 'openrouter')} · {route['provider']} · с повторами ≈ {route['cost_rub']:.4f} ₽ · без цены {route['unknown_price']}",
                markup=False,
            )
        if stats := data.get("inference_audit"):
            console.print(
                f"  Маршрут · подтверждено {stats.get('verified', 0)} · прямой API {stats.get('direct', 0)} · без подтверждения {stats.get('unverified', 0)} · расхождений {stats.get('mismatch', 0)}",
                style="yellow" if stats.get("mismatch") or stats.get("unverified") else "green",
            )
        if "path" in data:
            console.print("  → " + data["path"], markup=False)
        if data.get("ranking"):
            from harness.cli.reports import ranked_table

            console.print(
                ranked_table([(r["model"], r["scores"], r["attempts"]) for r in data["ranking"]])
            )
        if "attempts" in data:
            for row in data["attempts"]:
                q = (row["scores"] or {}).get("Q")
                score = (
                    f"Q {q:.2f}"
                    if q is not None
                    else "без оценки"
                    if row["success"]
                    else _no_solution(row)
                )
                console.print(
                    f"  {row['task']}  {row['model']}  №{row['run']}  {score}", markup=False
                )
    elif "errors" in data:
        if not data["errors"]:
            console.print("  Ошибок не найдено")
        for row in data["errors"]:
            reason = _no_solution(row) if not row["success"] else "не все тесты пройдены"
            console.print(f"  {row['task']}  {row['model']}  №{row['run']}  {reason}", markup=False)
    elif "tokens" in data:
        console.print(
            f"  {data['id']}  ·  токенов {data['tokens']:,}  ·  поиск {data['search_tokens']:,}  ·  ≈ {data['cost_rub']:.4f} ₽",
            markup=False,
        )
    elif "events" in data:
        if not data["events"]:
            console.print("  В журнале нет событий")
        for event in data["events"]:
            if data.get("diagnostics"):
                try:
                    stamp = (
                        datetime.fromisoformat(str(event.get("at")))
                        .astimezone()
                        .strftime("%H:%M:%S")
                    )
                except (ValueError, OverflowError, OSError):
                    stamp = "--:--:--"
                level = str(event.get("level", ""))
                color = {"ERROR": "red", "WARNING": "yellow", "INFO": "cyan"}.get(level, "dim")
                console.print(
                    f"  {stamp}  {level:7}  {str(event.get('component', '')):<10}  {event.get('event', '')}",
                    style=color,
                    markup=False,
                    highlight=False,
                )
                fields = [
                    f"{k}={v}"
                    for k, v in event.items()
                    if k
                    not in {
                        "format",
                        "at",
                        "level",
                        "component",
                        "event",
                        "run_id",
                        "split",
                        "command",
                    }
                ]
                if fields:
                    console.print(
                        "    " + "  ".join(fields), style="dim", markup=False, highlight=False
                    )
            else:
                console.print("  " + " · ".join(map(str, event.values())), markup=False)
    elif "estimate_rub" in data:
        console.print(
            f"  План · пар {data['pairs']} · попыток {data['attempts']} · ≈ {data['estimate_rub']} ₽\n  {data['note']}"
        )
        for name, cost in data.get("by_model_rub", {}).items():
            console.print(f"  {name}  ≈ {cost:.4f} ₽", markup=False)
        for route in data.get("routes", []):
            if profile := route.get("inference_profile"):
                effort = profile["reasoning_effort"] or "не задан"
                console.print(
                    f"  {route['model']} · {profile['gateway']} → {profile['endpoint']} · без fallback · reasoning {effort} · квантизация {profile.get('quantization') or 'не задана'}",
                    markup=False,
                )
        if data["unknown_price"]:
            console.print("  Есть модели без цены", style="yellow")
    elif data.get("status") == "stopping":
        console.print(f"  {data['id']} · Остановка после текущих пар", markup=False)
    else:
        console.print_json(json.dumps(data, ensure_ascii=False))
