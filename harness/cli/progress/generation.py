"""Живой экран генерации, в том числе когда stdout направлен через tee.

В терминале панель рисуется через /dev/tty; stdout остаётся обычным журналом.
Без управляющего терминала экран отключается, а этапы пишутся строками в журнал.
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field

from rich.align import Align
from rich.console import Group
from rich.table import Table
from rich.text import Text

from harness.cli.dashboard import DIM, GREEN, VIOLET, Dashboard, clock, header, line, metrics, rule
from harness.cli.ui import console
from harness.generate.usage.pricing import RUB_PER_USD, rubles


@dataclass
class ActivePair:
    task_id: str
    task_name: str
    model_name: str
    runs: int
    started: float
    stage_started: float = 0
    run: int = 0
    stage: str = "ожидает"
    tokens_input: int = 0
    tokens_output: int = 0
    cost: float = 0.0

    tools: deque = field(default_factory=lambda: deque(maxlen=3))
    calls: int = 0


class GenerationProgress(Dashboard):
    def __init__(
        self,
        *,
        total_pairs: int,
        subtitle: str = "",
        release: str = "",
        details: bool = False,
        total_runs: int,
        done_pairs: int = 0,
        done_runs: int = 0,
        tokens_input: int = 0,
        tokens_output: int = 0,
        cost: float = 0.0,
        journal=None,
    ) -> None:
        super().__init__()
        self.subtitle, self.release, self.details = subtitle, release, details
        self.initial = done_runs
        self.total_pairs = total_pairs
        self.total_runs = total_runs
        self.done_pairs = done_pairs
        self.done_runs = done_runs
        self.failed_runs = 0
        self.tokens_input = tokens_input
        self.tokens_output = tokens_output
        self.cost = cost
        self.journal = journal
        self.active: dict[tuple[str, str], ActivePair] = {}
        self.recent: deque[str] = deque(maxlen=3)

    def on_event(self, event, task_id, model_key, **data):
        if event == "resume_start":
            return
        if event == "tool":
            self.tool(task_id, model_key, data["summary"])
        else:
            getattr(self, event)(task_id=task_id, model_key=model_key, **data)

    def tool(self, task_id, key, label):
        with self._lock:
            pair = self.active[(task_id, key)]
            pair.calls += 1
            pair.tools.append(label)

    def pair_start(
        self, task_id: str, task_name: str, model_key: str, model_name: str, runs: int
    ) -> None:
        with self._lock:
            self.active[(task_id, model_key)] = ActivePair(
                task_id, task_name, model_name, runs, time.monotonic()
            )
            if not self.live:
                console.print(f"  → {task_id} · {model_name} · {runs} попытки", highlight=False)

    def stage(self, task_id: str, model_key: str, run: int, stage: str) -> None:
        with self._lock:
            pair = self.active.get((task_id, model_key))
            if pair is not None:
                if run and run != pair.run:
                    pair.started = time.monotonic()
                    pair.tokens_input = pair.tokens_output = pair.calls = 0
                    pair.cost = 0
                    pair.tools.clear()
                pair.run = run
                pair.stage_started = time.monotonic()
                pair.stage = stage
                if not self.live and (stage == "исследует метаданные" or stage == "пишет решение"):
                    console.print(
                        f"    {task_id} · {pair.model_name} · {run}/{pair.runs} · {stage}",
                        highlight=False,
                    )

    def usage(
        self, task_id: str, model_key: str, tokens_input: int, tokens_output: int, cost: float
    ) -> None:
        with self._lock:
            self.tokens_input += tokens_input
            self.tokens_output += tokens_output
            self.cost += cost
            pair = self.active.get((task_id, model_key))
            if pair is not None:
                pair.tokens_input += tokens_input
                pair.tokens_output += tokens_output
                pair.cost += cost

    def run_done(self, task_id: str, model_key: str, run: int, success: bool) -> None:
        with self._lock:
            self.done_runs += 1
            if not success:
                self.failed_runs += 1
            pair = self.active.get((task_id, model_key))
            if not self.live:
                label = pair.model_name if pair else model_key
                state = "ответ сохранён" if success else "ошибка; чекпойнт сохранён"
                console.print(
                    f"    {task_id} · {label} · {run}/{pair.runs if pair else '?'} · {state}"
                    f" · {self.done_runs}/{self.total_runs} · {self.tokens_input + self.tokens_output:,} ток."
                    f" · ≈ {rubles(self.cost)}",
                    highlight=False,
                )
            if pair is not None:
                pair.run = run
                pair.stage = "ответ сохранён" if success else "ошибка; чекпойнт сохранён"

    def pair_done(self, task_id: str, model_key: str, success: bool) -> None:
        with self._lock:
            self.done_pairs += 1
            pair = self.active.pop((task_id, model_key), None)
            label = f"{task_id} · {pair.model_name if pair else model_key}"
            self.recent.appendleft(f"{'готово' if success else 'ошибка'} · {label}")

    def _render(self):
        elapsed = time.monotonic() - self.started
        completed = self.done_runs - self.initial
        remaining = max(0, self.total_runs - self.done_runs)
        eta = clock(elapsed * remaining / completed) if completed else "—"
        width, height = self.size
        width = min(width, 104)
        compact = width < 72
        stats = [("Прошло", clock(elapsed)), ("Осталось ≈", eta)]
        if not compact:
            stats.extend(
                [
                    ("Вход · токены", _number(self.tokens_input)),
                    ("Выход · токены", _number(self.tokens_output)),
                ]
            )
        stats.append(("Тариф ≈", rubles(self.cost)))
        rows = [
            header(
                "Генерация",
                self.release,
                self.subtitle,
                "Генерации" if compact else "Общий прогресс",
                self.done_runs,
                self.total_runs,
                metrics(*stats),
            )
        ]
        if compact:
            rows.append(
                line(
                    "Токены",
                    f"↑ {_number(self.tokens_input)}  ↓ {_number(self.tokens_output)}",
                    DIM,
                    DIM,
                )
            )
        active = list(self.active.values())
        common = active and all(pair.task_id == active[0].task_id for pair in active)
        budget = height - 8 - int(compact) - int(bool(self.failed_runs))
        if self.journal is not None and budget >= 5:
            with self.journal.lock:
                amount = self.journal.cost * RUB_PER_USD + self.journal.rub
                missing = self.journal.unknown
            label = f"API за сеанс · {amount:.4f} ₽" + (f" · без цены {missing}" if missing else "")
            rows.append(line(label, "Токены после ответа" if width >= 64 else "", GREEN, DIM))
            budget -= 1
        if not active:
            rows.append(
                Text(
                    "Генерация завершена" if not remaining else "Подготовка следующей задачи…",
                    GREEN if not remaining else DIM,
                )
            )
            budget -= 1
        else:
            if common:
                pair = active[0]
                rows.append(line(f"{pair.task_id}  {pair.task_name}", "", "bold"))
            else:
                rows.append(line("В работе", f"Потоков {len(active)}", "bold", DIM))
            budget -= 1
            if compact:
                limit = max(1, (budget - 1) // 2)
                for pair in active[:limit]:
                    name = pair.model_name.removesuffix(" (OpenRouter)")
                    label = name if common else f"{pair.task_id} · {name}"
                    rows.append(line(label, _attempt(pair), "bold", VIOLET))
                    rows.append(line("  " + _stage(pair), _timer(pair), VIOLET, DIM))
                budget -= 2 * min(len(active), limit)
            else:
                limit = max(1, budget - 3)
                grid = Table.grid(expand=True, padding=(0, 1))
                if not common:
                    grid.add_column(width=10, no_wrap=True)
                grid.add_column(ratio=4, no_wrap=True, overflow="ellipsis")
                grid.add_column(width=7, justify="center", no_wrap=True)
                grid.add_column(ratio=5, no_wrap=True, overflow="ellipsis")
                grid.add_column(width=7, justify="right", no_wrap=True)
                grid.add_column(width=9, justify="right", no_wrap=True)
                grid.add_column(width=10, justify="right", no_wrap=True)
                columns = ([] if common else ["Задача"]) + [
                    "Модель",
                    "Повтор",
                    "Сейчас",
                    "Время",
                    "Токены",
                    "Тариф ≈",
                ]
                grid.add_row(*(Text(c, DIM) for c in columns))
                for pair in active[:limit]:
                    prefix = [] if common else [Text(pair.task_id, DIM)]
                    grid.add_row(
                        *prefix,
                        Text(pair.model_name.removesuffix(" (OpenRouter)"), "bold"),
                        _attempt(pair),
                        Text(_stage(pair), VIOLET),
                        _timer(pair),
                        _number(pair.tokens_input + pair.tokens_output),
                        rubles(pair.cost),
                    )
                if budget >= len(active) + 5:
                    rows.append(Text(""))
                    budget -= 1
                rows.append(grid)
                budget -= 1 + min(len(active), limit)
            if len(active) > limit:
                rows.append(Text(f"Ещё потоков · {len(active) - limit}", DIM))
                budget -= 1
            if self.details and budget >= 3:
                traces = [
                    (pair.model_name.removesuffix(" (OpenRouter)"), pair.tools[-1])
                    for pair in active[:limit]
                    if pair.tools
                ]
                if traces:
                    rows.extend([rule(), Text("Последний вызов по каждой модели", DIM)])
                    budget -= 2
                    for name, tool in traces[:budget]:
                        rows.append(line(f"{name}  ↳ {tool}", "", GREEN))
                        budget -= 1
        if self.failed_runs:
            rows.append(Text(f"Ошибок генерации · {self.failed_runs}", "yellow"))
        if self.recent and budget >= 2:
            rows.extend([rule(), line(self.recent[0], "", DIM)])
        return Align.left(Group(*rows), width=width)


def _number(value):
    return f"{value:,}".replace(",", " ")


def _attempt(pair):
    return f"{pair.run}/{pair.runs}" if pair.run else "—"


def _stage(pair):
    if pair.stage == "исследует метаданные":
        return "Изучает метаданные"
    if pair.stage in ("Генерация BSL · ожидание API", "пишет решение"):
        return "Ожидание API · код"
    return pair.stage


def _timer(pair):
    start = (
        pair.stage_started
        if "ожидание API" in pair.stage or pair.stage.startswith("Метаданные · раунд")
        else pair.started
    )
    return clock(time.monotonic() - (start or pair.started))
