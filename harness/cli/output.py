"""Вывод результатов команд и поток событий JSON Lines."""

import json

STATES = {
    "running": "Выполняется",
    "stopping": "Останавливается",
    "completed": "Завершён",
    "generated": "Ответы сохранены, без оценки",
    "partially_scored": "Оценён частично",
    "incomplete": "Не завершён",
}


def emit(data, machine):
    if machine:
        print(
            json.dumps({"schema_version": 1, **data}, ensure_ascii=False, default=str), flush=True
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
                f"  OpenRouter · {route['provider']} · с повторами ≈ {route['cost_rub']:.4f} ₽ · без цены {route['unknown_price']}",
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
                    f"Q {q:.2f}"
                    if q is not None
                    else "без оценки"
                    if row["success"]
                    else "нет ответа"
                )
                console.print(
                    f"  {row['task']}  {row['model']}  №{row['run']}  {score}", markup=False
                )
    elif "errors" in data:
        if not data["errors"]:
            console.print("  Ошибок не найдено")
        for row in data["errors"]:
            reason = "нет ответа" if not row["success"] else "не все тесты пройдены"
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
            console.print("  " + " · ".join(map(str, event.values())), markup=False)
    elif "estimate_rub" in data:
        console.print(
            f"  План · пар {data['pairs']} · попыток {data['attempts']} · ≈ {data['estimate_rub']} ₽\n  {data['note']}"
        )
        for name, cost in data.get("by_model_rub", {}).items():
            console.print(f"  {name}  ≈ {cost:.4f} ₽", markup=False)
        if data["unknown_price"]:
            console.print("  Есть модели без цены", style="yellow")
    elif data.get("status") == "stopping":
        console.print(f"  {data['id']} · Остановка после текущих пар", markup=False)
    else:
        console.print_json(json.dumps(data, ensure_ascii=False))
