"""Паспорта публичных выпусков. Запуск из корня проекта через python -m tools.release_docs."""

from harness import PRISM
from harness.bank import releases
from harness.bank.conditions import load_conditions
from harness.generate.config import load_generation
from harness.score.metrics import evaluation_for


def passport(data, params):
    key = data["id"]
    ev = data["evaluation"]
    conditions = load_conditions(key)
    tools = conditions.environment.tools
    constitution, protocol = evaluation_for(key)
    opened = len(releases.package_paths(PRISM, data))
    private = data.get("holdout") or {}
    closed = private.get("count", 0)
    status = {
        "collecting": "Наполняется",
        "draft": "Подготовка",
        "open": "Приём результатов",
        "fixed": "Завершён",
    }
    rows = [
        ("ID выпуска", f"`{key}`"),
        ("Семейство", data["family"]),
        ("Статус", status[data["status"]]),
        ("Категории", ", ".join(sorted(ev["environments"]))),
        ("Состав", f"{opened + closed} задач · открытых {opened} · закрытых {closed}"),
    ]
    if data.get("open_target") is not None:
        a, b = data["open_target"], private.get("target", 0)
        rows.append(("План выпуска", f"{a + b} задач · открытых {a} · закрытых {b}"))
    for name, field in [("Открытие", "opened_at"), ("Закрытие", "closed_at")]:
        if data.get(field):
            rows.append((name, data[field]))
    if freeze := data.get("integrity"):
        rows.append(("Фиксация состава", f"Редакция {freeze['revision']} · {freeze['frozen_at']}"))

    def table(items):
        return "\n".join(
            ["| Параметр | Значение |", "|---|---|", *(f"| {k} | {v} |" for k, v in items)]
        )

    generation = [
        ("Промпт кода", f"`{conditions.prompts.id}` · версия {conditions.prompts.version}"),
        (
            "Параметры генерации",
            f"`{conditions.params.profile}` · версия {conditions.params.version}",
        ),
        ("Независимых генераций на пару модель × задача", params["runs"]),
        ("Температура", params["temperature"]),
        ("Лимит выхода на один ответ с кодом, токенов", params["max_tokens"]),
    ]
    if tools.onec:
        profile = conditions.context
        limits = profile.limits.model_dump()
        generation.extend(
            [
                ("Контекст категории B", f"`{profile.id}` · версия {profile.version}"),
                (
                    "Стратегия поиска",
                    f"`{profile.strategy.id}` · интерфейс {profile.strategy.version}",
                ),
                ("Промпт поиска", f"`{profile.prompt.profile}` · версия {profile.prompt.version}"),
                ("Температура поиска", limits["temperature"]),
                ("Максимум раундов поиска", limits["rounds"]),
                (
                    "Лимит уникальных структур"
                    if limits["unique_structures"]
                    else "Лимит структур",
                    limits["structures"],
                ),
                ("Лимит выхода на один запрос поиска, токенов", conditions.metadata_max_tokens),
            ]
        )
    evaluation = [
        ("Профиль среды", f"`{conditions.environment.id}`"),
        ("Профиль SMOP", f"`{ev['smop_profile']}`"),
        ("Конституция", constitution.version),
        ("Протокол L1", protocol.version),
    ]
    if tools.onec:
        evaluation.extend(
            [
                ("Сборка 1С для B", tools.onec.build or tools.onec.version),
                ("Образ 1С", f"`{tools.onec.image}`"),
            ]
        )
    if tools.onescript:
        evaluation.append(("OneScript для A", tools.onescript.version))
    if tools.bsl_ls:
        categories = ", ".join(sorted(tools.bsl_ls.categories))
        evaluation.append(("BSL Language Server", f"{tools.bsl_ls.version} · {categories}"))
    notes = []
    if tools.onec:
        notes.append(
            "В категории B харнесс добавляет найденные структуры в системное сообщение "
            "после инструкции генерации кода. Условие задачи передаётся отдельным сообщением пользователя."
        )
    if key == releases.defaults().legacy_release:
        notes.append(
            "Для архива PRISM-1.0 указаны настройки повторного запуска. Если трасса поиска "
            "отсутствует, точный набор структур в исходном запросе неизвестен."
        )
    note = "\n\n".join(notes)
    return f"""# Паспорт {data["title"]}

<!-- Обновляется командой python -m tools.release_docs -->

{data["description"]}

## Банк задач

{table(rows)}

## Генерация по умолчанию

{table(generation)}

{note}

Параметры отдельных маршрутов и запуска могут отличаться. Для воспроизведения
конкретного эксперимента сверяйте настройки с его сохранёнными данными.

## Оценивание

{table(evaluation)}

Манифест выпуска — `releases/{key}.yaml`.
[Жизненный цикл](lifecycle.md) · [Другие выпуски](index.md) · [Архитектура](../architecture/index.md)

```bash
uv run prism tasks --release {key}
uv run prism check --static --release {key}
```
"""


def pages():
    config = load_generation()
    for data in releases.registered():
        key = data["id"]
        yield PRISM / "docs" / "releases" / f"{key}.md", passport(data, config.profiles[key])


if __name__ == "__main__":
    for path, content in pages():
        path.parent.mkdir(exist_ok=True)
        path.write_text(content, encoding="utf-8")
