# Подготовка и публикация результатов

## Открытые и закрытые задачи PRISM-1.1

Выпуск `prism-1.1-1226` находится в разработке. План выпуска — 25 открытых и 10 закрытых задач. Актуальный состав показывает `prism holdout status --release prism-1.1-1226`. Открытый банк работает без доступа к закрытому репозиторию.

```bash
uv run prism holdout status --release prism-1.1-1226
uv run prism tasks --release prism-1.1-1226
uv run prism generate --release prism-1.1-1226 --split open --mock canonical
```

Для следующего примера настройте [закрытое хранилище](../releases/holdout.md).
Команды выполняются в закрытом окружении.

```bash
uv run prism holdout verify --release prism-1.1-1226
uv run prism tasks --release prism-1.1-1226 --split all
uv run prism generate --release prism-1.1-1226 --split holdout --mock canonical --runs 1
# Подставьте путь к JSON, напечатанный генератором
uv run prism score --split holdout --experiment "$EXPERIMENT" --runner docker --full
uv run prism leaderboard --release prism-1.1-1226 --split holdout --full
```

Файлы закрытого и смешанного прогонов лежат в `runs/holdout/` и `runs/all/` закрытой копии. В каждом есть собственные `results/` и `work/`. Вывод терминала содержит имена задач. Сохраняйте журналы терминала только внутри закрытой копии. Реальная генерация передаёт условие задачи и запрошенные метаданные выбранному провайдеру. Режим `--mock` работает локально.

Перед официальной генерацией [зафиксируйте полный состав](../releases/holdout.md#freeze).
Порядок открытия и закрытия описан в [жизненном цикле выпуска](../releases/lifecycle.md).

### `prism publish`

Для каждой публикуемой модели нужен полный прогон `--split all`. Разные модели можно добавлять из разных экспериментов. В `AUTO_L1` укажите путь к `*_auto_l1.json` из закрытого `runs/all/results/runs/<release>/<имя>/scores/` или прежнего `runs/all/results/auto/`.

```bash
uv run prism publish --experiment "$AUTO_L1" --dry-run
uv run prism publish --experiment "$AUTO_L1" --write
```

Предпросмотр показывает агрегаты входного эксперимента. Запись после фиксации полного банка обновляет локальный `results/public/<release>.json` без отправки в сеть. Повтор тех же данных безопасен. Для замены уже принятой строки укажите `--write --replace-reason "исправлен замер нагрузки"` с фактической причиной. Причина и предыдущая редакция остаются в [закрытом реестре](../results-format.md).

Для Core нужны две попытки на каждую задачу. Отказ или лимит без кода дают нулевой вклад. Неизвестный исход и технический пропуск обязательного измерения блокируют допуск. У всех задач равный вес. В сводке есть разделы `open`, `holdout` и `all`. Перед публикацией в Git проверьте разрешённые агрегаты командой `uv run python tools/check_holdout.py <файлы>`.

## `prism submit`

Упаковать свой прогон для шеринга — так, чтобы автор бенчмарка мог влить его в лидерборд и
быть уверенным, что цифры сравнимы. Оценки L1 на разных версиях бенчмарка несравнимы, поэтому
к результату прикладывается `compat_hash` — отпечаток версии (метрика + набор задач).

```bash
# контрибьютор: упаковать свежую оценку
uv run prism submit                                # → results/submissions/<exp>_submission.json
uv run prism submit --experiment "$AUTO_L1"

# автор: принять чужой пакет
uv run prism submit --verify file_submission.json          # сверить версию бенчмарка
uv run prism submit --verify file_submission.json --generations experiment.json
uv run prism submit --verify file_submission.json --apply  # + влить в results/auto/
```

При совпадении отпечатка пакет можно вливать (`--apply` кладёт оценку в `results/auto/`,
дальше лидерборд пересобирает `prism docs`); не совпал — прогон на другой версии, цифры
несравнимы (код возврата `1`).

С `--generations` команда дополнительно сверяет идентификатор эксперимента и точный состав
прогонов по `task_id`, `model_id` и `run_index`. Для каждого успешного непустого ответа PRISM
заново считает SHA-256 по нормализованному коду и сравнивает его с хешем в submission и с
записанным хешем файла генераций, если он есть. Порядок записей роли не играет. Для частичной
оценки приложите генерации того же набора задач, моделей и прогонов. Любое расхождение
возвращает код `1` и блокирует `--apply`. Проверка выполняется без пересчёта SMOP.

## `prism docs`

Строит страницу `docs/leaderboards/<release>.md` из разрешённых для показа данных выпуска.
Без параметров используется выпуск из `releases/config/defaults.yaml`.

```bash
uv run prism docs --release prism-1.1-1226
uv run prism docs --all
```

PRISM-1.0 также обновляет сводку и бейджи в README и файл `site_data.json` своего выпуска.
Пока PRISM-1.1 в статусе `draft`, страница использует закреплённую сводку пилота
`results/auto/prism-1.1-1226/pilot_summary.json`. Она содержит только агрегаты по моделям.
Локальные эксперименты на отдельных задачах не меняют опубликованные цифры.
После открытия выпуска страница берёт официальный рейтинг из `results/public/<release>.json`. До первой публикации на странице указано отсутствие результатов.

[Обзор CLI](../cli/index.md) · [Справочник параметров](../cli/reference.md)
