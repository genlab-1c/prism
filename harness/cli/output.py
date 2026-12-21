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
    if row.get("incident"):
        return {
            "http_402": "HTTP 402 · запрос отклонён",
            "budget_guard": "запрос остановлен защитой бюджета",
            "unknown_cost": "неизвестны стоимость и исход запроса",
            "interrupted_search": "прерван поиск метаданных",
            "interrupted_code": "прервана генерация кода",
        }.get(row["incident"], "требуется разбор исхода")
    return {
        "refused": "отказ модели",
        "token_limit": "лимит исчерпан без кода",
        "unresolved": "требуется разбор исхода",
    }.get(row.get("outcome"), "нет ответа")


def _repetitions(row):
    labels = {"reasoning": "рассуждения", "response": "ответ"}
    fraction = row.get("repeated_reasoning_share")
    return (f" · повторяются {fraction:.1%} фрагментов рассуждений" if fraction else "") + "".join(
        f" · повтор ({labels[item['field']]}, символ {item['position']})"
        for item in row.get("repetitions", [])
    )


def _number(value):
    if value is None:
        return "—"
    return f"{value:,}".replace(",", " ")


def _cost(usage):
    if usage.get("cost_source") in ("api", "partial"):
        usd, rub = usage["reported_usd"], usage["reported_rub"]
        label = "API"
        if usage["cost_source"] == "partial":
            label = f"известно по API ({usage['priced_requests']}/{usage['requests']})"
        if not usd and rub:
            return f"{label} {rub:.6f} ₽"
        extra = f" + {rub:.6f} ₽" if rub else ""
        return f"{label} ${usd:.8f}{extra} (≈ {usage['cost_rub']:.4f} ₽)"
    estimate = f"по прайсу ≈ {usage['cost_rub']:.4f} ₽"
    if usage.get("requests"):
        estimate += f" · цены API {usage['priced_requests']}/{usage['requests']}"
    return estimate


def status_panel(row, *, compact=False):
    """Единый снимок для status и живого терминала."""
    from rich.text import Text

    g = row["generation"]
    u = row["usage"]
    state = STATES.get(row["status"], row["status"])
    result = Text()
    result.append(f"  {row['id']}  {row['release']} · {row['category']}   {state}", style="bold")
    result.append(
        f"\n  Испытания {g['completed']}/{g['total']} · в работе {g.get('in_progress', 0)} · ошибок {g['failed']} · SMOP {row['evaluation']['completed']}/{g['total']}",
        style="default",
    )
    result.append(
        f"\n  Всего за прогон · {_number(u['tokens'])} ток.\n  Расходы · {_cost(u)}",
        style="default",
    )
    if compact:
        return result
    result.append(
        f"\n  Поиск {_number(u['search_tokens'])} · код {_number(u['code_tokens'])} · запросов API {u['requests']}",
        style="dim",
    )
    if waits := row.get("waiting_api_seconds"):
        result.append(
            "\n  Ожидание API · " + ", ".join(f"{t} с" for t in waits) + " · токены после ответа",
            style="dim",
        )
    if row.get("reasoning_repeats"):
        result.append(
            f"\n  Признаки зацикливания рассуждений · {row['reasoning_repeats']} из {g['completed']}",
            style="yellow",
        )
    if g.get("without_code"):
        result.append(
            f"\n  Из завершённых без кода · {g['without_code']} (отказ или лимит)", style="dim"
        )
    if g.get("unresolved"):
        result.append(
            f"\n  Требуют разбора · {g['unresolved']} · из них HTTP 402 · {g['http_402']} · не начато {g['unstarted']}",
            style="yellow",
        )
        if row["status"] == "incomplete" and g["completed"] + g["unresolved"] == g["total"]:
            result.append(
                "\n  Очередь исчерпана. resume пропустит спорные попытки.", style="yellow"
            )
    if call := row.get("last_request"):
        stage = "поиск" if call["stage"] == "metadata" else "код"
        incoming = _number(call["input_tokens"]) if call["input_tokens"] is not None else "—"
        outgoing = _number(call["output_tokens"]) if call["output_tokens"] is not None else "—"
        elapsed = f" · {call['seconds']:.1f} с" if call.get("seconds") is not None else ""
        result.append(
            f"\n  Последний ответ API ({stage}) · вход {incoming} · выход {outgoing}{elapsed}",
            style="default",
        )
    if last := row.get("last_attempt"):
        limit = last["finish_reason"] in ("length", "max_tokens")
        reason = last.get("reasoning_tokens")
        detail = f" · рассуждения {_number(reason)}" if reason else ""
        if limit:
            detail += (
                " · лимит без кода"
                if last.get("outcome") == "token_limit"
                else " · достигнут лимит"
            )
        result.append(
            f"\n  Последняя попытка · {_number(last['tokens'])} ток. · {last['seconds']:g} с"
            f"\n  Выход модели при генерации · {_number(last['output_tokens'])}{detail}",
            style="yellow" if limit else "default",
        )
    if stats := row.get("inference_audit"):
        result.append(
            f"\n  Маршрут · подтверждено {stats.get('verified', 0)} · прямой API {stats.get('direct', 0)} · без подтверждения {stats.get('unverified', 0)} · расхождений {stats.get('mismatch', 0)}",
            style="yellow" if stats.get("mismatch") or stats.get("unverified") else "green",
        )
    return result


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
            console.print(status_panel(r, compact="experiments" in data))
        if "routing" in data:
            route = data["routing"]
            console.print(
                f"  {route.get('gateway', 'openrouter')} · {route['provider']} · текущий сеанс с повторами ≈ {route['cost_rub']:.4f} ₽ · без цены {route['unknown_price']}",
                markup=False,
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
                    "в работе"
                    if row.get("in_progress")
                    else f"Q {q:.2f}"
                    if q is not None
                    else "без оценки"
                    if row["success"]
                    else _no_solution(row)
                )
                console.print(
                    f"  {row['task']}  {row['model']}  №{row['run']}  {score}{_repetitions(row)}",
                    markup=False,
                )
    elif "errors" in data:
        if not data["errors"]:
            console.print("  Ошибок не найдено")
        for row in data["errors"]:
            reason = _no_solution(row) if not row["success"] else "не все тесты пройдены"
            console.print(
                f"  {row['task']}  {row['model']}  №{row['run']}  {reason}{_repetitions(row)}",
                markup=False,
            )
    elif "tokens" in data:
        console.print(
            f"  {data['id']}  ·  всего за прогон {_number(data['tokens'])} ток.  ·  поиск {_number(data['search_tokens'])}  ·  код {_number(data['code_tokens'])}  ·  {_cost(data)}",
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
