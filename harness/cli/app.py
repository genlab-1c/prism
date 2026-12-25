"""Разбор аргументов и маршрутизация prism и python -m harness.cli."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from harness import __version__ as VERSION
from harness.bank import holdout, releases
from harness.cli.commands import artifacts, bank, evaluation, generation, models, reports
from harness.cli.quickstart import print_quickstart
from harness.cli.routing import MainParser, add_json_options
from harness.cli.ui import console

# Русификация стандартных строк argparse (заголовки справки и тексты ошибок). argparse
# берёт их через модульный gettext-хелпер `_`; подменяем его словарём-переводчиком. Важно
# сделать это ДО создания парсеров — дефолтные группы («команды»/«параметры») и текст -h
# вычисляются в момент конструирования ArgumentParser.
_HELP_RU: dict[str, str] = {
    "usage: ": "использование: ",
    "positional arguments": "позиционные аргументы",
    "options": "параметры",
    "optional arguments": "параметры",
    "show this help message and exit": "показать эту справку и выйти",
    "show program's version number and exit": "показать версию и выйти",
    "the following arguments are required: %s": "не хватает обязательных аргументов: %s",
    "unrecognized arguments: %s": "неизвестные аргументы: %s",
    "argument %s: %s": "аргумент %s: %s",
    "argument %(argument_name)s: %(message)s": "аргумент %(argument_name)s: %(message)s",
    "invalid choice: %(value)r (choose from %(choices)s)": (
        "недопустимое значение %(value)r (допустимо: %(choices)s)"
    ),
    "invalid %(type)s value: %(value)r": "недопустимое значение %(type)s: %(value)r",
    "expected one argument": "ожидался один аргумент",
    "expected at least one argument": "ожидался хотя бы один аргумент",
    "ambiguous option: %(option)s could match %(matches)s": (
        "неоднозначная опция: %(option)s подходит под %(matches)s"
    ),
    "%(prog)s: error: %(message)s\n": "%(prog)s: ошибка: %(message)s\n",
    "unknown parser %(parser_name)r (choices: %(choices)s)": (
        "неизвестная команда %(parser_name)r (доступно: %(choices)s)"
    ),
}
argparse._ = lambda message: _HELP_RU.get(message, message)  # type: ignore[attr-defined]


def _argument_error_ru(self: argparse.ArgumentError) -> str:
    """Русский текст ошибки аргумента: префикс «argument» в ArgumentError.__str__ зашит
    без gettext (Python 3.10), поэтому словарём не ловится — локализуем сам __str__."""
    if self.argument_name is None:
        return str(self.message)
    return f"аргумент {self.argument_name}: {self.message}"


argparse.ArgumentError.__str__ = _argument_error_ru  # type: ignore[method-assign]


def _add_runtime_flags(parser: argparse.ArgumentParser) -> None:
    """Флаги исполнения (дублируют env PRISM_CONCURRENCY/RUNNER/BSL) — общие для score/check."""
    parser.add_argument(
        "--concurrency",
        type=int,
        default=None,
        metavar="N",
        help="параллельных прогонов (поверх ENV и config/execution.yaml)",
    )
    parser.add_argument(
        "--runner",
        choices=["local", "docker"],
        default=None,
        help="песочница оси M (поверх env PRISM_RUNNER)",
    )
    parser.add_argument(
        "--bsl",
        choices=["local", "docker"],
        default=None,
        help="инструмент осей S/O — BSL LS (поверх env PRISM_BSL)",
    )


def build_parser() -> argparse.ArgumentParser:
    ap = MainParser(
        prog="prism",
        description="PRISM · Бенчмарк генерации кода 1С",
        epilog=(
            "Быстрый старт без API и Docker\n"
            "  prism releases\n"
            "  prism run --tasks P1-1-001 --mock --score later --dry-run\n"
            "  Замените --dry-run на --yes для записи пробного эксперимента.\n\n"
            "Справка по команде    prism <команда> --help\n"
            "Для автоматизации     prism status --json   ·   prism logs ID --follow --json"
        ),
    )
    ap.add_argument(
        "--version", action="version", version=f"prism {VERSION}", help="показать версию и выйти"
    )
    # без подкоманды — не ошибка, а шпаргалка (см. main); поэтому required=False
    sub = ap.add_subparsers(dest="command", required=False, metavar="<команда>")

    ge = sub.add_parser(
        "generate",
        help="только генерация ответов, без скоринга",
        description="Сохранить ответы без оценки. Для вызовов API нужны --models и --yes. Без списка моделей --dry-run рассчитывает смету всего каталога.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Примеры:\n"
            "  prism generate --tasks P1-1-001 --mock           записать ответы из эталонов\n"
            "  prism generate --tasks P1-1-001 --models KEY --dry-run        смета стоимости без сети\n"
            "  prism generate --tasks P1-1-001 --models KEY --yes  запросы к API\n"
            "  prism generate --tasks P1-1-001 P1-1-002 --models KEY --max-cost 5 --yes"
        ),
    )
    ge.add_argument("--category", choices=["A", "B"], help="категория задач")
    ge.add_argument(
        "--release",
        default=None,
        help="выпуск из releases/ (по умолчанию из releases/config/defaults.yaml)",
    )
    ge.add_argument("--repeat-reason", help="причина повторного эксперимента для аудита")
    ge.add_argument(
        "--runs", type=int, default=None, help="число независимых генераций на задачу и модель"
    )
    ge.add_argument("--edition", default="core", help="издание из editions/ (по умолчанию core)")
    ge.add_argument("--provider", help="канал из prism providers, например aitunnel или openrouter")
    ge.add_argument("--models", nargs="+", default=None, help="ключи из prism models")
    ge.add_argument(
        "--tasks",
        "--task",
        nargs="+",
        default=None,
        help="ID задач через пробел (по умолчанию вся выбранная категория)",
    )
    ge.add_argument(
        "--concurrency",
        type=int,
        default=None,
        help="параллельных пар задача×модель (по умолчанию из config/execution.yaml или ENV)",
    )
    ge.add_argument(
        "--max-cost",
        dest="max_cost",
        type=float,
        default=None,
        metavar="USD",
        help="лимит в USD для совместимости. В рублях используйте --max-cost-rub",
    )
    ge.add_argument(
        "--max-cost-rub",
        type=float,
        metavar="RUB",
        help="не начинать новые пары после достижения бюджета в рублях",
    )
    ge.add_argument(
        "--retries",
        type=int,
        help="повторов запроса кода при временном сбое (по умолчанию из профиля выпуска)",
    )
    ge.add_argument(
        "--dry-run",
        action="store_true",
        help="только план и смета, без запросов, записи и запуска скоринга",
    )
    ge.add_argument(
        "--mock",
        nargs="?",
        const="canonical",
        default=None,
        choices=["canonical", "stub"],
        help="имитация без API, результаты записываются; модель mock/echo "
        "(canonical — отдаёт эталон задачи, stub — заглушку; по умолчанию canonical)",
    )
    ge.add_argument(
        "--metadata-max-tokens",
        type=int,
        help="лимит ответа на раунд поиска метаданных с --endpoint",
    )
    from harness.generate.adapters.registry import REASONING_EFFORTS

    ge.add_argument(
        "--reasoning-effort",
        choices=REASONING_EFFORTS,
        help="режим рассуждения на обоих этапах с --endpoint, по умолчанию из маршрута",
    )
    from harness.schemas.inference import QUANTIZATIONS

    ge.add_argument(
        "--quantization",
        choices=QUANTIZATIONS,
        help="квантизация всех запросов с --endpoint, например fp8",
    )
    routing = ge.add_mutually_exclusive_group()
    routing.add_argument(
        "--endpoint",
        help="исполнитель или slug варианта внутри OpenRouter или AITUNNEL, без переключения",
    )
    routing.add_argument(
        "--openrouter-provider",
        help="только указанный провайдер OpenRouter, с журналом запросов и цен",
    )
    ge.add_argument(
        "--details",
        action="store_true",
        help="подробности прогресса в терминале (без --json)",
    )
    ge.set_defaults(func=generation.cmd_generate)

    lb = sub.add_parser(
        "leaderboard",
        help="рейтинги по сохранённым оценкам",
        description="Рейтинги выпуска без пересчёта. Во время наполнения банка доступны локальные оценки L1. Для одной таблицы укажите файл оценок через --experiment.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Примеры:\n"
            "  prism leaderboard            сохранённые рейтинги выпуска\n"
            "  prism leaderboard --full     + построчная таблица S·M·O·P·Q и срезы по тегам"
        ),
    )
    lb.add_argument("--release", default=None, help="последний лидерборд выбранного выпуска")
    lb.add_argument(
        "--experiment",
        type=Path,
        default=None,
        metavar="AUTO_L1",
        help="путь к results/auto/<release>/*_auto_l1.json (по умолчанию свежайший каждой категории)",
    )
    lb.add_argument(
        "--full", action="store_true", help="добавить построчную таблицу S·M·O·P·Q и срезы по тегам"
    )
    lb.set_defaults(func=evaluation.cmd_leaderboard)

    sc = sub.add_parser(
        "score",
        help="оценить сохранённые ответы по SMOP",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Примеры:\n"
            "  prism score                          свежий прогон A и B → два лидерборда\n"
            "  prism score --full                   + построчные детали S·M·O·P·Q\n"
            "  prism score --models ygpt5_lite ygpt51_pro\n"
            "                                       оценить только эти модели, дозаписать в auto_l1\n"
            "  prism score --tasks P1-1-001 P1-1-002\n"
            "                                       оценить только эти задачи на всех моделях\n"
            "  prism score --runner docker          ось M в песочнице Docker"
        ),
    )
    sc.add_argument(
        "--experiment",
        type=Path,
        default=None,
        help="ID из prism experiments или путь к experiment_*.json. По умолчанию последний прогон каждой категории",
    )
    sc.add_argument("--release", default=None, help="последний эксперимент выбранного выпуска")
    sc.add_argument("--edition", default="core", help="издание из editions/ (по умолчанию core)")
    sc.add_argument("--provider", help="канал из prism providers")
    sc.add_argument(
        "--models",
        nargs="+",
        default=None,
        metavar="KEY",
        help="оценить только эти модели (ключи каталога) с дозаписью в существующий auto_l1; "
        "прежние модели не пересчитываются",
    )
    sc.add_argument(
        "--tasks",
        "--task",
        dest="task",
        nargs="+",
        default=None,
        metavar="ID",
        help="оценить только эти задачи (напр. --tasks P1-1-001 P1-1-002) с дозаписью в auto_l1; "
        "прочие задачи не пересчитываются. Комбинируется с --models",
    )
    sc.add_argument(
        "--out",
        type=Path,
        default=None,
        help="куда писать (по умолчанию results/auto/<release>/<exp>_auto_l1.json)",
    )
    sc.add_argument(
        "--full", action="store_true", help="построчная таблица S·M·O·P·Q и срезы вместо лидерборда"
    )
    _add_runtime_flags(sc)
    sc.set_defaults(func=evaluation.cmd_score)
    rb = sub.add_parser(
        "rebuild",
        help="восстановить файл эксперимента из чекпойнтов",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Зачем: после дозапуска новых моделей через resume рулон-json содержит только\n"
            "пары последнего --models, а .parts хранят полный набор. Команда приводит json\n"
            "к полному составу с диска (источник правды — .parts).\n\n"
            "Пример:\n"
            "  prism rebuild ИМЯ_ЭКСПЕРИМЕНТА"
        ),
    )
    rb.add_argument("experiment", help="имя эксперимента или путь к experiment_*.json / *.parts")
    rb.set_defaults(func=generation.cmd_rebuild)

    ch = sub.add_parser(
        "check",
        help="проверка целостности контрактов, заданий, эталонов",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Примеры:\n"
            "  prism check                  полная проверка (гейт перед коммитом)\n"
            "  prism check --static         проверить пакеты без исполнения кода\n"
            "  prism check --tasks P1-1-001       быстро: эталон только задачи P1-1-001\n"
            "  prism check --release prism-1.0-0626 --category A     эталоны только категории A"
        ),
    )
    mode = ch.add_mutually_exclusive_group()
    mode.add_argument(
        "--controls",
        action="store_true",
        help="выполнить контрольные решения по controls/manifest.yaml вместо эталонов",
    )
    mode.add_argument(
        "--static",
        action="store_true",
        help="проверить контракты и пакеты без запуска 1С, OneScript и Docker",
    )
    ch.add_argument("--release", default=None, help="проверить выбранный выпуск")
    ch.add_argument(
        "--tasks",
        "--task",
        dest="task",
        nargs="+",
        default=None,
        metavar="ID",
        help="выбрать задачи для проверки (например, --tasks P1-1-001)",
    )
    ch.add_argument(
        "--category",
        default=None,
        choices=["A", "B"],
        help="выбрать категорию эталонов или пакетов для --static",
    )
    _add_runtime_flags(ch)
    ch.set_defaults(func=evaluation.cmd_check)

    ar = sub.add_parser(
        "artifacts",
        help="логи 1С для выбранной задачи, модели и попытки",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Примеры:\n"
            '  prism artifacts --release prism-1.0-0626 B12 "Qwen3.8 27b"          вывести логи в терминал\n'
            '  prism artifacts --release prism-1.0-0626 B19 "Claude Opus 5" --run 1 --out /tmp/raw   сохранить файлами'
        ),
    )
    ar.add_argument("task", nargs="?", help="id задачи, напр. B12")
    ar.add_argument("model", nargs="?", help="имя модели (подстрока, регистр не важен)")
    ar.add_argument(
        "--export",
        action="store_true",
        help="собрать сырьё всех опубликованных оценок в results/artifacts.jsonl.gz (для репозитория)",
    )
    ar.add_argument("--release", help="ID выпуска из prism releases")
    ar.add_argument("--run", type=int, help="номер попытки с 1, если их несколько")
    ar.add_argument("--auto", default=None, metavar="PATH", help="файл оценок (по умолч. свежий)")
    ar.add_argument("--out", default=None, metavar="DIR", help="сохранить файлами в каталог")
    ar.set_defaults(func=artifacts.cmd_artifacts)

    ad = sub.add_parser(
        "audit",
        help="проверить соответствие ответов и сохранённых оценок",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Чем отличается от check: check проверяет ОПРЕДЕЛЕНИЕ бенчмарка (задачи, эталоны,\n"
            "контракты), audit — его РЕЗУЛЬТАТЫ (связку рулона с оценками, согласованность осей,\n"
            "условия прогона, дрейф). Аудит ничего не правит.\n\n"
            "Примеры:\n"
            "  prism audit                      оба прогона, сводка в терминал\n"
            "  prism audit --category B         только платформенные задачи\n"
            "  prism audit --out audit.md       плюс подробный отчёт со списками записей\n"
            "  prism audit --baseline results/auto/snapshots/<дата>_before_hygiene\n"
            "                                   сверить с базовой линией (что изменилось и где)"
        ),
    )
    ad.add_argument("--release", default=None, help="выпуск банка для аудита")
    ad.add_argument("--category", default=None, choices=["A", "B"], help="только эта категория")
    ad.add_argument(
        "--experiment", default=None, metavar="PATH", help="генерации соответствующего эксперимента"
    )
    ad.add_argument(
        "--auto", default=None, metavar="PATH", help="файл оценок (по умолчанию свежий)"
    )
    ad.add_argument(
        "--baseline", default=None, metavar="DIR", help="каталог снимка для сверки дрейфа"
    )
    ad.add_argument(
        "--out", default=None, metavar="PATH", help="записать подробный отчёт (markdown)"
    )
    ad.set_defaults(func=evaluation.cmd_audit)

    tk = sub.add_parser("tasks", help="открыть список задач выбранного выпуска")
    tk.add_argument("--release", default=None, help="показать задачи выбранного выпуска")
    tk.set_defaults(func=bank.cmd_tasks)

    rl = sub.add_parser("releases", help="показать выпуски банка задач")
    rl.add_argument("name", nargs="?", default=None, help="id одного выпуска")
    rl.set_defaults(func=bank.cmd_releases)

    md = sub.add_parser("models", help="показать каталог моделей (ключи для --models, без сети)")
    md.add_argument("--search", help="фильтр по ключу, модели, поставщику или каналу")
    md.add_argument("--provider", help="только модели выбранного канала")
    md.set_defaults(func=models.cmd_models)
    sub.add_parser("providers", help="каналы доступа и размещение моделей").set_defaults(
        func=models.cmd_providers
    )

    dc = sub.add_parser(
        "docs",
        help="обновить страницы рейтингов или каталог задач",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Без параметров обновляет выпуск по умолчанию. Для первого выпуска также обновляет README и данные витрины.\n"
            "При наполнении банка страница показывает текущий состав без локальных оценок."
        ),
    )
    selection = dc.add_mutually_exclusive_group()
    selection.add_argument("--release", help="ID выпуска банка задач")
    selection.add_argument(
        "--all", action="store_true", dest="all_releases", help="все выпуски с оценками"
    )
    selection.add_argument(
        "--catalog", action="store_true", help="только пересобрать tasks/README.md"
    )
    dc.set_defaults(func=reports.cmd_docs)

    cg = sub.add_parser(
        "charts",
        help="построить графики лидерборда в SVG и PNG",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Рендерит ранжир по Q, профиль по осям SMOP и радар для топ-N моделей\n"
            "(по A и B) в results/charts/. Нужен matplotlib: uv sync --group charts.\n"
            "Примеры:\n"
            "  prism charts\n"
            "  prism charts --top 6 --out docs/assets/charts"
        ),
    )
    cg.add_argument("--out", default=None, help="каталог вывода (по умолчанию results/charts/)")
    cg.add_argument(
        "--top", type=int, default=8, help="сколько моделей на радаре/сравнении (по умолчанию 8)"
    )
    cg.set_defaults(func=reports.cmd_charts)

    dr = sub.add_parser(
        "doctor",
        help="проверить окружение, инструменты и ключи без запросов",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Не делает прогонов в 1С и сетевых вызовов — только смотрит, что установлено.",
    )
    dr.add_argument("--release", help="проверить инструменты и сборку 1С выбранного выпуска")
    dr.set_defaults(func=models.cmd_doctor)

    pg = sub.add_parser(
        "ping",
        help="проверить API выбранных моделей (расходует токены)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Шлёт по одному короткому запросу на модель → расходует немного токенов.\n"
            "Примеры:\n"
            "  prism ping --models KEY"
        ),
    )
    pg.add_argument("--provider", help="канал из prism providers")
    pg.add_argument(
        "--models",
        required=True,
        nargs="+",
        default=None,
        metavar="KEY",
        help="ключи из prism models через пробел",
    )
    pg.set_defaults(func=models.cmd_ping)

    sb = sub.add_parser(
        "submit",
        help="подготовить свой пакет результатов или проверить чужой",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Примеры:\n"
            "  prism submit                         собрать пакет из свежей оценки L1\n"
            "  prism submit --verify file.json      сверить чужой пакет с этим репо\n"
            "  prism submit --verify file.json --apply   + влить в results/auto/"
        ),
    )
    sb.add_argument("--release", default=None, help="выпуск банка для упаковки или проверки")
    sb.add_argument(
        "--experiment",
        type=Path,
        default=None,
        metavar="AUTO_L1",
        help="путь к results/auto/<release>/*_auto_l1.json для упаковки (по умолчанию свежайший)",
    )
    sb.add_argument(
        "--verify",
        type=Path,
        default=None,
        metavar="FILE",
        help="режим автора: сверить отпечаток пакета с текущим репозиторием",
    )
    sb.add_argument(
        "--generations",
        type=Path,
        metavar="EXPERIMENT",
        help="с --verify: сверить задачи, попытки и хеши исходных ответов",
    )
    sb.add_argument(
        "--apply",
        action="store_true",
        help="с --verify: при совместимости влить оценку в results/auto/",
    )
    sb.set_defaults(func=reports.cmd_submit)

    for command in (ge, sc, ch, tk, lb, rb):
        command.add_argument(
            "--split",
            choices=holdout.SPLITS,
            default="open",
            help="раздел выпуска (по умолчанию open)",
        )
    pub = sub.add_parser("publish", help="проверить и выгрузить агрегаты полного прогона локально")
    pub.add_argument(
        "--experiment",
        type=Path,
        required=True,
        metavar="ID_OR_AUTO_L1",
        help="ID из prism experiments --release RELEASE --split all или путь к оценке AUTO_L1",
    )
    pub.add_argument(
        "--collecting",
        action="store_true",
        help="сводка текущего состава в results/collecting/ без допуска в официальный рейтинг",
    )
    mode = pub.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="предпросмотр без записи")
    mode.add_argument(
        "--write",
        action="store_true",
        help="записать сводку локально (по умолчанию в results/public/)",
    )
    pub.add_argument("--replace-reason", help="основание замены ранее принятой оценки модели")
    pub.set_defaults(func=reports.cmd_publish)
    ho = sub.add_parser("holdout", help="сверка состава или фиксация закрытого банка")
    ho.add_argument("action", choices=("status", "verify", "freeze"))
    ho.add_argument("--release", required=True)
    ho.set_defaults(func=bank.cmd_holdout)
    from harness.cli.commands import experiments

    experiments.install(sub, ge)

    add_json_options(sub)
    ge.add_argument(
        "--resume",
        metavar="EXP_NAME",
        help="Только для старых чекпойнтов без плана. Для новых используйте prism resume ID.",
    )
    return ap


def _dispatch(args):
    """Журнал открывается для запуска после проверки раздела и путей."""
    from harness.utils.diagnostics import bind, log, session

    if args.command not in {"generate", "run", "resume", "score", "check", "audit"} or (
        getattr(args, "dry_run", False)
        or getattr(args, "static", False)
        or (
            args.command in {"generate", "run", "resume"}
            and not getattr(args, "yes", False)
            and not (args.command == "generate" and args.mock)
        )
    ):
        return args.func(args)
    with session(args.command):
        bind(release=getattr(args, "release", None))
        code = args.func(args)
        report = log.warning if code else log.info
        report("command_finished", extra={"exit_code": code})
        return code


def main(argv: list[str] | None = None) -> int:
    from harness.settings import load_runtime_env

    load_runtime_env()  # .env → os.environ (рантайм-переменные PRISM_* работают из .env)
    parser = build_parser()
    raw = sys.argv[1:] if argv is None else argv
    if "--json" in raw:
        from contextlib import redirect_stderr
        from io import StringIO

        from harness.cli.output import emit

        diagnostic = StringIO()
        try:
            with redirect_stderr(diagnostic):
                args = parser.parse_args(raw)
        except SystemExit as exc:
            if not exc.code:
                return 0
            emit({"ok": False, "error": diagnostic.getvalue().strip().splitlines()[-1]}, True)
            return 2

    else:
        args = parser.parse_args(raw)
    if not getattr(args, "command", None):
        print_quickstart()
        return 0
    split = getattr(args, "split", "open")
    try:
        if args.command in ("run", "generate", "score"):
            from harness.generate.catalog import resolve_keys
            from harness.generate.config import load_generation

            provider = getattr(args, "provider", None)
            if provider and not args.models:
                raise ValueError("--provider требует --models")
            if args.models:
                args.models = resolve_keys(load_generation().models, args.models, provider)
        if args.command == "status" and split != "open" and not args.id and not args.release:
            args.release = releases.defaults().default_release
        if split != "open" and not (
            getattr(args, "release", None)
            or getattr(args, "experiment", None)
            or getattr(args, "id", None)
        ):
            raise ValueError("Для holdout и all нужен --release или явный эксперимент")
        from harness import PRISM

        selected = getattr(args, "release", None)
        if selected or args.command in ("generate", "run"):
            selected = selected or releases.defaults().default_release
            manifest = releases.manifest(PRISM, selected)
        if args.command in ("generate", "run"):
            if args.max_cost_rub is not None:
                from harness.generate.usage.pricing import RUB_PER_USD

                if args.max_cost is not None:
                    raise ValueError("Укажите один лимит: --max-cost-rub или --max-cost")
                args.max_cost = args.max_cost_rub / RUB_PER_USD
            args.release = selected
            fixed = manifest.get("category")
            if fixed and args.category not in (None, fixed):
                raise ValueError(f"Выпуск {selected} поддерживает только категорию {fixed}")
            args.category = args.category or fixed
            if not args.category:
                raise ValueError("Для этого выпуска укажите --category A или B")
        with holdout.session(split):
            if split == "open" and args.command in ("score", "audit", "submit"):
                from harness.experiments.paths import archived_input

                field = "generations" if args.command == "submit" else "experiment"
                if original := getattr(args, field, None):
                    resolved = archived_input(
                        holdout.storage() / "results",
                        Path(original),
                        releases.defaults().legacy_release,
                    )
                    setattr(args, field, resolved)
            source = getattr(args, "experiment", None)
            if (
                args.command == "score"
                and source
                and not source.is_file()
                and source.parent == Path(".")
            ):
                from harness.experiments.registry import find

                args.experiment = source = find(str(source))
            if split != "open":
                if not getattr(args, "json", False):
                    console.print(f"Закрытый режим {split} · {holdout.storage()}")
                if isinstance(source, Path):
                    holdout.inside(holdout.storage() / "results", source)
                if args.command != "check" and getattr(args, "release", None):
                    from harness.bank.tasks import load_tasks

                    tasks = load_tasks(release=args.release)
                    chosen = getattr(args, "tasks", None) or getattr(args, "task", None) or []
                    if set(chosen) - {t.id for t in tasks}:
                        raise ValueError("Запрошенные задачи отсутствуют в выбранном разделе")
            return _dispatch(args)
    except SystemExit as exc:
        if getattr(args, "json", False) and isinstance(exc.code, str):
            emit({"ok": False, "error": exc.code}, True)
            return 2
        raise
    except (ValueError, OSError, RuntimeError) as exc:
        if getattr(args, "json", False):
            from harness.cli.output import emit

            emit({"ok": False, "error": str(exc)}, True)
            return 2
        parser.error(str(exc))
