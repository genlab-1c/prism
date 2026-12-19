---
description: "PRISM — открытый бенчмарк качества генерации кода 1С:Предприятие (BSL). Оценка исполнением по методике SMOP: компилятор, скрытые тесты, синтетическая база 1С."
---

<p align="center">
  <img src="assets/locklight.png#only-light" alt="PRISM — многомерная оценка генерации кода 1С" width="450">
  <img src="assets/lockdark.png#only-dark" alt="PRISM — многомерная оценка генерации кода 1С" width="450">
</p>

# PRISM

PRISM проверяет, как модели пишут код для 1С:Предприятия. Харнесс запускает
решение на синтетической базе и показывает, где возникла ошибка — при компиляции,
в логике, при работе с метаданными или под нагрузкой.

**Первый раз здесь?** [О проекте](introduction/about.md) → [проверка без API](introduction/getting-started.md)
→ [первый эксперимент](guides/first-experiment.md) → [разбор результата](guides/results.md).

## Какой выпуск выбрать

[PRISM-1.1](releases/prism-1.1-1226.md) выбран по умолчанию. Банк ещё наполняется.
Цифры пилота описывают только его выборку. Для воспроизведения завершённого
[PRISM-1.0](releases/prism-1.0-0626.md) явно выберите соответствующий выпуск.

## Куда перейти

| Цель | Страницы |
|---|---|
| Сравнить модели | [Лидерборды](leaderboards/index.md) · [SMOP](methodology/smop.md) · [Расчёт Q](methodology/aggregation.md) |
| Запустить модель | [Установка](guides/installation.md) · [Доступ и ресурсы](reference/environment-variables.md) · [Стоимость](methodology/economics.md) |
| Найти команду | [Шпаргалка](cli/cheatsheet.md) · [Справочник CLI](cli/reference.md) · [Автоматизация](cli/automation.md) |
| Обновить рабочую копию | [Переход на 2.0.0](introduction/migration.md) · [Журнал изменений](archive/changelog.md) |
| Проверить эксперимент | [Методология](methodology/index.md) · [Данные запуска](architecture/results-format.md) · [Диагностика](guides/troubleshooting.md) |
| Подготовить задачу | [Пакет](task-authoring/index.md) · [Проверка](task-authoring/validation.md) · [Жизненный цикл банка](releases/lifecycle.md) |
| Изменить харнесс | [Архитектура](architecture/index.md) · [Настройки](architecture/configuration.md) · [Принятые решения](adr/README.md) |
| Принять участие | [Способы участия](community/contributing.md) · [Внешние прогоны](community/submissions.md) · [Исследования](community/research.md) |

Термины интерфейса и файлов результатов собраны в [глоссарии](reference/glossary.md).
