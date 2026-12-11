"""Общий экран для generate и score. Rich обновляет часы даже во время запроса."""

import os
import time
from contextlib import ExitStack
from threading import RLock

from rich.console import Console, Group
from rich.live import Live
from rich.progress_bar import ProgressBar
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

from harness.cli import theme
from harness.cli.theme import AMBER as AMBER
from harness.cli.theme import DIM as DIM
from harness.cli.theme import GREEN as GREEN
from harness.cli.theme import RULE
from harness.cli.theme import VIOLET as VIOLET
from harness.cli.theme import title as brand
from harness.cli.ui import console


def clock(seconds):
    minutes, sec = divmod(int(seconds), 60)
    return f"{minutes:02}:{sec:02}"


def line(left, right="", style="", accent=VIOLET):
    grid = Table.grid(expand=True, padding=(0, 1), pad_edge=False)
    grid.add_column(ratio=1, no_wrap=True, overflow="ellipsis")
    grid.add_column(justify="right", no_wrap=True, overflow="ellipsis")
    grid.add_row(left if isinstance(left, Text) else Text(left, style), Text(right, accent))
    return grid


def metrics(*values):
    grid = Table.grid(expand=True)
    for _ in values:
        grid.add_column(ratio=1)
    grid.add_row(*(Text(k, DIM, no_wrap=True, overflow="ellipsis") for k, _ in values))
    grid.add_row(*(Text(v, "bold", no_wrap=True, overflow="ellipsis") for _, v in values))
    return grid


def rule():
    return Rule(style=RULE)


def header(title, right, subtitle, phase, done, total, stats):
    # Rich ProgressBar сам не завершает строку перед следующей метрикой.
    bar = Table.grid(expand=True)
    bar.add_column(ratio=1)
    bar.add_row(
        ProgressBar(
            total=max(total, 1),
            completed=done,
            complete_style=VIOLET,
            finished_style=GREEN,
            style=RULE,
        )
    )
    return Group(
        line(brand(title), right, accent=DIM),
        Text(subtitle, DIM, no_wrap=True, overflow="ellipsis"),
        rule(),
        line(
            phase, f"{done} / {total}  ·  {done / total:.0%}" if total else "0 / 0", "bold", GREEN
        ),
        bar,
        stats,
        rule(),
    )


class Dashboard(ExitStack):
    def __init__(self):
        super().__init__()
        self.started = time.monotonic()
        self._lock = RLock()
        self.screen = None

    @property
    def live(self):
        return self.screen is not None

    def __enter__(self):
        target = console
        if not console.is_terminal and not os.getenv("CI"):
            try:
                tty = self.enter_context(open("/dev/tty", "w", encoding="utf-8"))
                target = Console(file=tty)
            except OSError:
                pass
        if target.is_interactive:
            self.screen = target
            self.enter_context(
                Live(
                    console=target,
                    get_renderable=self.frame,
                    refresh_per_second=4,
                    redirect_stdout=False,
                    redirect_stderr=False,
                    transient=True,
                )
            )
        return self

    @property
    def size(self):
        target = self.screen or console
        size = target.size
        return (
            size._replace(width=max(1, size.width - 2 * theme.MARGIN))
            if target.is_terminal
            else size
        )

    def frame(self):
        with self._lock:
            frame = self._render()
            return theme.inset(frame) if (self.screen or console).is_terminal else frame
