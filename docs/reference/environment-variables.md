# Переменные окружения

Создайте локальный `.env` по [образцу](https://github.com/genlab-1c/prism/blob/main/.env.example).
Укажите только параметры своего маршрута. Харнесс читает файл автоматически.
Переменная процесса имеет приоритет над значением из файла. Если для настройки
предусмотрен явный флаг CLI, он имеет приоритет над обоими источниками.
Не прикладывайте `.env` к Issue или результатам.

## Доступ к моделям

| Переменная | Назначение |
|---|---|
| `OPENROUTER_API_KEY` | Ключ OpenRouter |
| `GIGACHAT_AUTH_KEY`, `GIGACHAT_SCOPE` | Доступ к GigaChat и область авторизации |
| `YANDEX_API_KEY`, `YANDEX_FOLDER_ID` | Ключ Yandex Cloud и ID каталога |
| `ONEC_NAPARNIK_API_KEY` | Ключ API 1С:Напарника |
| `TAOTOKEN_CODING_API_KEY` | Ключ TaoToken Coding |
| `KIMI_CODE_API_KEY` | API-ключ подписки из Kimi Code Console |
| `OPENAI_COMPAT_API_KEY` | Ключ совместимого сервера, если требуется |
| `PRISM_PROXY_RU`, `PRISM_PROXY_INTL` | Адреса прокси соответствующих групп каналов |
| `PRISM_API_MIN_INTERVAL` | Минимальный интервал запросов в секундах на процесс |
| `PRISM_HTTP_TIMEOUT` | Увеличивает время ожидания ответа API в секундах, если значение выше текущего лимита |

## Исполнение и диагностика

| Переменная | Назначение |
|---|---|
| `PRISM_RUNNER`, `PRISM_BSL` | Режимы запуска OneScript и BSL Language Server. Для недоверенного кода используйте Docker |
| `PRISM_JAVA` | Путь к Java для локального BSL Language Server |
| `PRISM_GENERATION_CONCURRENCY` | Параллельность генерации |
| `PRISM_SCORE_CONCURRENCY` | Параллельность оценки |
| `PRISM_CHECK_CONCURRENCY` | Параллельность проверки задач |
| `PRISM_CONCURRENCY` | Прежний общий лимит для оценки и проверки при отсутствии отдельных значений |
| `PRISM_ONEC_MEMORY`, `PRISM_ONEC_CPUS` | Лимиты памяти и CPU одного контейнера 1С |
| `PRISM_LOG_LEVEL` | Общий уровень [технического журнала](../architecture/configuration.md#technical-log) |
| `PRISM_HOLDOUT_ROOT` | Абсолютный путь к [закрытой копии](../releases/holdout.md) за пределами проекта |
| `PRISM_NO_CACHE` | Значение `1` отключает кеш измерений для повторной проверки |
| `PRISM_NO_ANIM` | Непустое значение отключает анимацию заставки CLI |

Перед запуском проверьте [доступность инструментов](../guides/installation.md)
и [лимиты ресурсов](../guides/evaluation.md#check-resources).
