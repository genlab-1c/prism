"""Стартовый экран prism без параметров. Только чтение манифестов."""

import os

from rich.text import Text

from harness import __version__
from harness.bank import releases
from harness.cli import ui
from harness.cli.commands.bank import RELEASE_STATES
from harness.cli.theme import ACCENT, DIM, GREEN, RULE, VIOLET

STEPS = (
    ("Проверить окружение", "prism doctor"),
    ("Посмотреть выпуски", "prism releases"),
    ("Посмотреть задачи", "prism tasks"),
    ("Каталог моделей", "prism models"),
    ("Запланировать эксперимент", "prism run --help"),
    ("Список экспериментов", "prism experiments"),
    ("Следить за прогоном", "prism status --follow"),
    ("Посмотреть результаты", "prism leaderboard"),
)
HELP = (
    ("Все команды", "prism --help"),
    ("Справка по команде", "prism <команда> --help"),
    ("Установка и тесты", "make setup-all · make test"),
)


def print_quickstart():
    console = ui.console
    width = max(1, min(84, console.width - 4))
    warning = "Нет выпусков"
    try:
        default = releases.defaults().default_release
        banks = list(releases.registered())
    except (OSError, ValueError) as error:
        banks = []
        warning = f"Ошибка чтения выпусков · {error}"

    def line(*parts):
        console.print(Text.assemble("  ", *parts))

    def divider():
        line(("─" * width, RULE))

    def pair(label, value, column=30):
        if width < column + len(value):
            line(label)
            line((value, ACCENT))
        else:
            line(label.ljust(column), (value, ACCENT))

    ui.print_logo()
    line(
        ("Открытый бенчмарк оценки и исследования LLM для ", "bold"),
        ("1С", "bold #F4B400"),
        ("   =^.^=" if os.environ.get("PRISM_FUN") else "", DIM),
    )
    site = "prism.genlab-1c.ru"
    github = "github.com/genlab-1c/prism"
    info = f"GenLab-1C · v{__version__} · MIT License"
    author = "Автор: Данила Андреев"
    if width >= max(len(info), len(author)) + len(github) + 3:
        pair(info, site, width - len(site))
        pair(author, github, width - len(github))
    else:
        line((info, DIM))
        line(author)
        line((site, ACCENT))
        line((github, ACCENT))

    divider()
    line(("БАНКИ ЗАДАЧ", "bold " + VIOLET))
    if not banks:
        line((warning, DIM))
    column = 30 if width >= 68 else 20
    for bank in banks:
        selected = bank["id"] == default
        year, month = bank["month"].split("-")
        name = f"{bank['title']} ({month}{year[-2:]})"
        count = len(bank["tasks"]) + (bank.get("holdout") or {}).get("count", 0)
        noun = (
            "задач"
            if 11 <= count % 100 <= 14
            else {1: "задача", 2: "задачи", 3: "задачи", 4: "задачи"}.get(count % 10, "задач")
        )
        status = RELEASE_STATES[bank["status"]]
        style = VIOLET if bank["status"] == "draft" else GREEN
        label = Text(("● " if selected else "○ ") + name, "bold " + ACCENT if selected else DIM)
        stats = Text.assemble((f"{count} {noun}".ljust(13), DIM), (status, style))
        if selected and width >= 40:
            stats.append("  ·  по умолчанию", DIM)
        if width >= 58 and max(column, label.cell_len + 2) + stats.cell_len <= width:
            label.pad_right(max(2, column - label.cell_len))
            line(label, stats)
        else:
            line(label)
            line(stats)
            if selected and width < 40:
                line(("по умолчанию", DIM))
    divider()
    line(("БЫСТРЫЙ СТАРТ", "bold " + VIOLET))
    for label, command in STEPS:
        pair(label, command)
    divider()
    for label, command in HELP:
        pair(label, command)
    console.print()
