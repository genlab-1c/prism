"""Проверка синтаксиса примеров без запуска обработчиков команд."""

import re
import shlex

import pytest

from harness import PRISM
from harness.cli.app import build_parser
from tools.cli_reference import REFERENCE, render_reference

PAGES = [
    PRISM / "README.md",
    PRISM / "CONTRIBUTING.md",
    PRISM / "CHANGELOG.md",
    *sorted((PRISM / "docs").rglob("*.md")),
    *sorted((PRISM / "tasks").rglob("README.md")),
]
BLOCK = re.compile(
    r"^[ \t]*(?P<fence>`{3,}|~{3,})(?P<language>[^\n]*)\n"
    r"(?P<body>.*?)^[ \t]*(?P=fence)[ \t]*$",
    re.M | re.S,
)
COMMAND = re.compile(r"^(?:\$ )?(?:\w+=\S+\s+)*(?:uv run\s+)?prism(?:\s|$)")


def examples(markdown):
    for block in BLOCK.finditer(markdown):
        if block["language"].strip() not in ("", "bash", "sh", "shell", "console", "zsh"):
            continue
        command = ""
        continued = False
        start = markdown.count("\n", 0, block.start("body")) + 1
        for offset, line in enumerate(block["body"].splitlines()):
            if continued:
                command += " " + line.strip()
            else:
                number = start + offset
                command = line.strip()
            continued = command.endswith("\\")
            if continued:
                command = command[:-1]
            elif match := COMMAND.match(command):
                yield number, command[match.end() :].split(" |", 1)[0]


@pytest.mark.parametrize("source", PAGES, ids=lambda path: str(path.relative_to(PRISM)))
def test_documented_commands_parse(source):
    parser = build_parser()
    for number, command in examples(source.read_text(encoding="utf-8")):
        try:
            parser.parse_args(shlex.split(command, comments=True))
        except SystemExit as exc:
            if exc.code:
                pytest.fail(f"{source}:{number} — prism {command}")


def test_cli_reference_is_current():
    assert REFERENCE.read_text(encoding="utf-8") == render_reference(), (
        "Обновите справочник командой uv run python -m tools.cli_reference"
    )
