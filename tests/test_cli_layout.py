"""Проверки терминальных панелей без 1С и API."""

from io import StringIO

import pytest
from rich.console import Console
from rich.text import Text

from harness.cli import theme
from harness.cli.progress.generation import GenerationProgress
from harness.cli.progress.score import ScoreProgress


@pytest.mark.parametrize("width,height", [(40, 16), (80, 24), (120, 30)])
@pytest.mark.parametrize("tty", [False, True])
@pytest.mark.parametrize("mode", ["generate", "score"])
def test_workers_and_progress_fit(width, height, mode, tty):
    stream = StringIO()
    screen = Console(file=stream, width=width, height=height, force_terminal=tty, color_system=None)
    if mode == "generate":
        view = GenerationProgress(
            total_pairs=12, total_runs=24, done_runs=4, details=True, release="prism-1.1-1226"
        )
        view.screen = screen
        for i in range(10):
            view.pair_start("P1-1-003", "Тестовая задача", str(i), "Gemini 3.8 Flash", 2)
            view.stage("P1-1-003", str(i), 1, "Метаданные")
            view.tool("P1-1-003", str(i), "Справочник")
    else:
        view = ScoreProgress(24, "prism-1.1-1226", "Docker")
        view.screen = screen
        for i in range(10):
            view.start(i, f"P1-1-003 · Модель · №{i + 1}", "Тестовая задача")
            view.stage(i, "Метаданные")
            view.axis_done(i, "S", 10, {})
        view.finish(0, {"M": 10, "Q": 7}, False)
    screen.print(view.frame())
    lines = stream.getvalue().splitlines()
    assert len(lines) <= height
    assert any("Метаданные" in row for row in lines)
    assert any(row.startswith(("  " if tty else "") + "Прошло") for row in lines)
    assert any("━" in row and "Прошло" not in row for row in lines)
    if height == 16:
        assert "Ещё" in stream.getvalue()


@pytest.mark.parametrize("tty", [True, False])
def test_output_margin(tty):
    stream = StringIO()
    screen = Console(file=stream, width=35, force_terminal=tty, color_system=None)
    theme.output(screen, Text("Экран"))
    assert stream.getvalue().rstrip() == ("  " if tty else "") + "Экран"
