"""Сборка docs/cli/reference.md из того же парсера, что и prism --help."""

import argparse
from html import escape

from harness import PRISM
from harness.cli.app import build_parser
from harness.cli.routing import GROUPS

REFERENCE = PRISM / "docs/cli/reference.md"


def _label(action):
    flags = ", ".join(action.option_strings)
    if action.nargs == 0:
        return flags
    value = action.metavar or action.dest.upper()
    if action.nargs == "?":
        value = f"[{value}]"
    elif action.nargs == "+":
        value = f"{value} [{value} …]"
    elif action.nargs == "*":
        value = f"[{value} …]"
    return f"{flags} {value}".strip()


def _parameters(parser):
    yield "| Аргумент | Назначение |"
    yield "|---|---|"
    for action in parser._actions:
        if action.help == argparse.SUPPRESS or isinstance(action, argparse._SubParsersAction):
            continue
        parts = [escape(action.help or "", quote=False)]
        if action.required:
            parts.append("**Обязательно**")
        if action.choices:
            parts.append("Допустимые значения " + ", ".join(f"`{v}`" for v in action.choices))
        if action.nargs == "?" and action.const is not None:
            parts.append(f"Без значения `{action.const}`")
        if action.default not in (None, False, argparse.SUPPRESS):
            parts.append(f"По умолчанию `{action.default}`")
        info = " · ".join(filter(None, parts)).replace("|", r"\|").replace("\n", " ")
        yield f"| `{_label(action)}` | {info} |"
    for group in parser._mutually_exclusive_groups:
        rule = "Выберите один параметр" if group.required else "Укажите не более одного параметра"
        yield ""
        yield rule + " из " + ", ".join(f"`{_label(a)}`" for a in group._group_actions) + "."


def render_reference():
    parser = build_parser()
    commands = parser.commands.choices
    descriptions = {a.dest: a.help for a in parser.commands._choices_actions}
    names = [name for _, group in GROUPS for name in group.split()]
    if sorted(names) != sorted(commands):
        raise ValueError("Сверьте группы команд CLI с парсером")
    lines = [
        "# Справочник CLI",
        "",
        "<!-- Автогенерация. Обновить командой uv run python -m tools.cli_reference -->",
        "Вызов из корня проекта — `uv run prism КОМАНДА [параметры]`. "
        "Квадратные скобки обозначают необязательную часть, многоточие допускает несколько значений. "
        "Имена через запятую обозначают один аргумент.",
        "",
        "Здесь приведены ограничения парсера. Условия запуска зависят также от выпуска, "
        "окружения и выбранного режима. См. [примеры](cheatsheet.md) и [автоматизацию](automation.md).",
        "",
        *_parameters(parser),
    ]
    for title, group in GROUPS:
        lines.extend(["", f"## {title}"])
        for name in group.split():
            lines.extend(
                [
                    "",
                    f"### `prism {name}`",
                    "",
                    descriptions[name],
                    "",
                    *_parameters(commands[name]),
                ]
            )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    REFERENCE.write_text(render_reference(), encoding="utf-8", newline="\n")
