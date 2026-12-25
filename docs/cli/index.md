# Командная строка PRISM

Запускайте `uv run prism` из корня проекта. На стартовом экране отмечен текущий выпуск.
Сейчас это **PRISM-1.1**. Он находится в разработке. Для исторического банка укажите
`--release prism-1.0-0626`. Явный ID эксперимента сохраняет привязку к его выпуску.

[Шпаргалка](cheatsheet.md) · [Все команды и параметры](reference.md) · [Автоматизация](automation.md)

```bash
uv run prism
uv run prism --help
uv run prism run --help
```

## Команды одним взглядом

| Действие | Команды |
|---|---|
| Проверить установку и выбрать выпуск | `doctor`, `releases`, `tasks` |
| Выбрать маршрут и проверить доступ | `models`, `providers`, `ping` (платный запрос) |
| Выполнить эксперимент или отдельный этап | `run`, `generate`, `score` |
| Найти и продолжить прогон | `experiments`, `status`, `logs`, `stop`, `resume` |
| Посмотреть ответы, стоимость, сбои и оценки | `results`, `usage`, `errors`, `artifacts`, `leaderboard` |
| Проверить данные и восстановить файл из чекпойнтов | `check`, `audit`, `holdout`, `rebuild` |
| Подготовить материалы | `docs`, `charts`, `submit`, `publish` |

## Практические руководства

<a id="check-resources"></a>
<a id="prism-check"></a>
<a id="prism-score"></a>
<a id="diagnostic-logs"></a>
<a id="prism-publish"></a>
<a id="prism-submit"></a>
<a id="prism-generate"></a>

- [Установка и проверка окружения](../guides/installation.md) и [выбор выпуска](../guides/releases.md)
- [Первый эксперимент без API и Docker](../guides/first-experiment.md)
- [Генерация ответов](../guides/generation.md) и [оценка решений](../guides/evaluation.md)
- [Разбор результатов](../guides/results.md) и [публикация](../guides/publication.md)
- [Расчёт ресурсов](../guides/evaluation.md#check-resources) и [диагностика](../guides/troubleshooting.md#diagnostic-logs)

!!! note "Где исполняется код кандидата"
    По умолчанию — **в Docker-песочнице** (код от нейросети недоверенный): категория A в
    образах `prism-onescript` + `prism-bsl-ls`, категория B — в `prism-onec`. Хостовый режим
    включается явно (`--runner local` / `--bsl local`). На баллы режим не влияет — только на
    то, где крутится песочница.
