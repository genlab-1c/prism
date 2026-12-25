# Шпаргалка CLI

Выполняйте команды из корня проекта после [установки](../guides/installation.md).

## Проверить окружение и выбрать задачи

```bash
uv run prism --version
uv run prism releases
uv run prism doctor
uv run prism tasks
uv run prism check --static
uv run prism providers
uv run prism models --provider openrouter
```

## Посмотреть план без вызовов API

```bash
uv run prism run --tasks P1-1-001 --mock --score later --dry-run
uv run prism run --tasks P1-1-001 --models deepseek-v4-flash@openrouter --dry-run
```

[Как записать первый эксперимент](../guides/first-experiment.md) · [Как оценить ответы](../guides/evaluation.md)

## Найти эксперимент и проверить ход работы

Возьмите ID из первой команды и подставьте его во вторую строку.

```bash
uv run prism experiments
ID=experiment_id
uv run prism status "$ID"
# Полный прогон основного выпуска, из закрытого хранилища
uv run prism status --split all --follow
uv run prism logs "$ID" --follow
uv run prism errors "$ID"
uv run prism usage "$ID"
uv run prism results "$ID"
```

Ctrl+C завершает просмотр журнала. [Остановка и возобновление эксперимента](../guides/troubleshooting.md).

## Проверить публикацию активного банка

Найдите ID полного прогона и подставьте его вместо `experiment_id`.
Команда с `--dry-run` проверяет сводку без записи.

```bash
uv run prism experiments --release prism-1.1-1226 --split all
ID=experiment_id
uv run prism status "$ID" --split all
uv run prism publish --experiment "$ID" --collecting --dry-run
```

[Публикация сводки и открытых решений](../guides/publication.md)

## Сравнить результаты

```bash
uv run prism leaderboard
uv run prism leaderboard --release prism-1.0-0626
```

Первая команда читает оценки текущего выпуска. На новой машине локальных оценок может ещё не быть.
Вторая показывает исторический банк.

[Все параметры](reference.md) · [Машинный вывод](automation.md)
