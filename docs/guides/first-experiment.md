# Первый эксперимент

## Пробный запуск без расходов

Из корня проекта после [установки](installation.md) посмотрите задачи и проверьте план.
Для PRISM-1.1 категория B выбирается автоматически.

```bash
uv run prism tasks
uv run prism run --tasks P1-1-001 --mock --score later --dry-run
```

Проверьте выпуск и задачу. Теперь запишите локальный эксперимент.
Режим `--mock` берёт эталон из пакета задачи, а `--score later` откладывает оценку.
Для этого шага не нужны API, Docker и 1С.

```bash
uv run prism run --tasks P1-1-001 --mock --score later --yes
uv run prism experiments
```

Ожидаемое состояние — `generated`. Ответы уже записаны, баллов пока нет.
Для оценки понадобится [окружение 1С](evaluation.md).

## Как найти ответы и продолжить прогон

Получите ID через `uv run prism experiments --release prism-1.1-1226`.
В примерах замените значение переменной на этот ID.

```bash
ID=experiment_id
uv run prism status "$ID" --json
uv run prism logs "$ID" --follow
uv run prism usage "$ID" --json
uv run prism errors "$ID" --json
uv run prism results "$ID" --json
```

Поток журнала можно закрыть через Ctrl+C. Для остановки самого эксперимента
после текущих пар используйте `uv run prism stop "$ID"`. Продолжение по сохранённому
плану — `uv run prism resume "$ID" --yes`. Оно может потребовать новых расходов.
Команда `rebuild` восстанавливает файл эксперимента из сохранённых частей.

Для автоматизации используйте `--json` у поддерживающих его команд.
Проверяйте код завершения процесса до обработки вывода.

## План с реальной моделью

```bash
uv run prism releases
uv run prism providers
uv run prism models --provider openrouter
uv run prism run --release prism-1.1-1226 --category B --tasks P1-1-001 --models deepseek-v4-flash@openrouter --dry-run --json
```

Проверьте число попыток, лимиты и маршрут. Чтобы выполнить этот план, замените
`--dry-run` на обязательное подтверждение `--yes`. Реальная генерация расходует средства. Оценивание можно отложить через `--score later`.

[Отдельная генерация](generation.md) · [Разбор результатов](results.md) · [JSON для агентов](../cli/automation.md)

[Обзор CLI](../cli/index.md) · [Справочник параметров](../cli/reference.md)
