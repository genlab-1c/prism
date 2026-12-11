"""События оценки поступают из рабочих потоков в порядке завершения."""

import time
from collections import deque
from pathlib import Path

from rich.align import Align
from rich.console import Group
from rich.text import Text

from harness import PRISM
from harness.cli.dashboard import (
    AMBER,
    DIM,
    GREEN,
    VIOLET,
    Dashboard,
    clock,
    header,
    line,
    metrics,
    rule,
)
from harness.cli.theme import AXES, data_table
from harness.cli.theme import title as brand
from harness.cli.ui import console
from harness.evaluation.events import infra
from harness.generate.usage.pricing import RUB_PER_USD, rubles
from harness.stats.leaderboard import display_score, model_ranks, model_summaries


def value(score):
    return "—" if score is None else f"{score:g}"


class ScoreProgress(Dashboard):
    def __init__(self, total, release, runner):
        super().__init__()
        self.total, self.release, self.runner = total, release, runner
        self.done = self.solved = self.errors = 0
        self.phase = "Подготовка"
        self.active = {}
        self.recent = deque(maxlen=3)

    def on_event(self, event, candidate, **data):
        if event == "phase":
            self.set_phase(data["stage"])
        elif event == "start":
            self.start(candidate, **data)
        elif event == "stage":
            self.stage(candidate, data["stage"])
        elif event == "axis_done":
            self.axis_done(candidate, data["axis"], data["score"], data)
        elif event == "done":
            self.finish(candidate, data["scores"], data["infra"])

    def set_phase(self, phase):
        with self._lock:
            self.phase = phase
            if not self.live:
                console.print(Text(f"  ◆ {phase} · {self.done}/{self.total}"))

    def start(self, key, label, name):
        with self._lock:
            self.active[key] = dict(
                label=label, name=name, started=time.monotonic(), stage="Подготовка"
            )

    def stage(self, key, stage):
        with self._lock:
            item = self.active[key]
            item["stage"] = stage
            if not self.live:
                console.print(Text(f"  {item['label']} · {stage}"))

    def axis_done(self, key, axis, score, detail):
        with self._lock:
            grade = f"{axis} {value(score)}"
            total = detail.get("meaning_total", detail.get("total"))
            if axis == "M" and total:
                passed = detail.get("meaning_passed", detail.get("passed"))
                grade += f"  ({passed}/{total} тестов)"
            self.active[key].setdefault("grades", []).append(grade)

    def finish(self, key, scores, error):
        with self._lock:
            item = self.active.pop(key)
            self.done += 1
            self.solved += scores.get("M") == 10
            self.errors += error
            grades = "  ".join(f"{a} {value(scores.get(a))}" for a in "SMOPQ")
            if error:
                grades = "Ошибка среды · " + grades
            self.recent.appendleft((item["label"], grades, AMBER if error else GREEN))
            if not self.live:
                console.print(Text(f"  {self.done}/{self.total} · {item['label']} · {grades}"))

    def _render(self):
        stats = metrics(
            ("Прошло", clock(time.monotonic() - self.started)),
            ("M = 10", f"{self.solved} / {self.done}"),
            ("Сбои среды", str(self.errors)),
        )
        rows = [
            header(
                "Оценка · L1",
                self.runner,
                f"SMOP · {self.release} · осталось {self.total - self.done}",
                self.phase,
                self.done,
                self.total,
                stats,
            )
        ]
        width, height = self.size
        available = max(2, height - 9)
        limit = min(len(self.active), max(1, (available - 1) // 2))
        hidden = len(self.active) - limit
        depth = (available - bool(hidden)) // max(1, limit)
        for item in list(self.active.values())[:limit]:
            rows.append(
                line(
                    "◉ " + item["label"],
                    clock(time.monotonic() - item["started"]),
                    "bold " + VIOLET,
                    DIM,
                )
            )
            if depth >= 3:
                rows.append(line("  " + item["name"], "", DIM))
            rows.append(line("  " + item["stage"], "", "bold"))
            if depth >= 4 and item.get("grades"):
                rows.append(line("  " + "   ·   ".join(item["grades"]), "", GREEN))
        if hidden:
            rows.append(Text(f"Ещё решений · {hidden}", DIM))
        left = height - 8 - len(rows) - 2
        per_result = 2 if width < 88 else 1
        if self.recent and left >= per_result:
            rows += [rule(), Text("Последние результаты", "bold")]
            for label, grades, color in list(self.recent)[: left // per_result]:
                if per_result == 2:
                    rows.extend([line(label), line(grades, "", color)])
                else:
                    rows.append(line(label, grades, "", color))
        return Align.left(Group(*rows), width=min(self.size.width, 104))


def outcome_summary(result):
    """Итоги по измеренным попыткам. Значения и места берём из общей статистики."""
    summaries = model_summaries(result)
    ranks = model_ranks(summaries)
    solved = sum(row["solved"] for row in summaries.values())
    attempts = sum(row["attempts"] for row in summaries.values())
    label = Text.assemble(("Все тесты прошли  ", DIM), (f"{solved} из {attempts}", "bold " + GREEN))
    if not ranks:
        return Group(label, Text("Нет измеренных оценок Q", AMBER))
    winner = next(iter(ranks))
    leader = Text.assemble(
        ("Лидер по Q  ", DIM),
        (winner, "bold"),
        ("   " + f"{display_score(summaries[winner]['scores']['Q'], 2):.2f} / 10", "bold " + GREEN),
    )
    table = data_table(expand=True)
    table.add_column("Модель", ratio=1)
    table.add_column("Все тесты", justify="right", no_wrap=True)
    wide = console.width >= 72
    if wide:
        for axis, color in AXES.items():
            table.add_column(axis, justify="right", header_style="bold " + color, no_wrap=True)
    if wide and console.width >= 84:
        table.add_column("Полнота", justify="right", style=DIM)
    table.add_column("Q", justify="right", style="bold " + GREEN, no_wrap=True)
    for name in ranks:
        row = summaries[name]
        model = Text(name, "bold" if name == winner else "default")
        score = row["scores"]
        cells = [f"{row['solved']}/{row['attempts']}"]
        if wide:
            cells.extend(
                "—" if score[a] is None else f"{display_score(score[a]):.1f}" for a in AXES
            )
        if wide and console.width >= 84:
            cells.append(f"{row['coverage']:.0%}" if row["coverage"] is not None else "—")
        if not wide:
            model.append(
                "\n"
                + "  ".join(
                    a + " " + (f"{display_score(score[a]):.1f}" if score[a] is not None else "—")
                    for a in AXES
                ),
                DIM,
            )
        cells.append(f"{display_score(score['Q'], 2):.2f}")
        table.add_row(model, *cells)
    return Group(leader, label, table)


def completion(experiment, result, elapsed, paths, partial=False, *, details=True, demo=False):
    """Покрытие всего сохранённого эксперимента, в том числе при дозаписи."""
    pairs = experiment["task_results"]
    runs = [r for pair in pairs for r in pair["runs"]]
    scored = [r for pair in result["tasks"] for r in pair["runs"]]
    total = len(runs)
    answers = sum(bool(r.get("response")) for r in runs)
    traces = sum(bool(r.get("context_trace")) for r in runs)
    measured = sum(r["scores"].get("Q") is not None for r in scored)
    errors = sum(infra(r) for r in scored)
    tasks = len({p["task_id"] for p in pairs})
    models = len({p["model_id"] for p in pairs})
    counts = {len(p["runs"]) for p in pairs}
    repeats = str(next(iter(counts))) if len(counts) == 1 else "разное число"
    complete = (
        total
        and answers == measured == total
        and not errors
        and (experiment.get("category") != "B" or traces == total)
    )
    title = "Эксперимент завершён" if complete else "Неполные результаты"
    if partial:
        title = "Выборочная оценка · общая сводка"
    cost = experiment.get("total_cost")
    price = rubles(cost, experiment.get("rub_per_usd", RUB_PER_USD)) if cost is not None else "—"
    if demo and complete:
        title = "Итоги сохранённого прогона"
    items = [
        brand(title, color=GREEN if complete else AMBER),
        Text(
            f"{result['release']}  ·  Задач {tasks}  ·  Моделей {models}  ·  Повторов {repeats}",
            DIM,
        ),
        rule(),
    ]
    if result.get("leaderboard_view") == "quality":
        items.append(outcome_summary(result))
        items.append(Text("Q — средний балл из 10. «Все тесты» — доля успешных попыток.", DIM))
    if demo:
        items.append(Text(f"Стоимость исходного прогона ≈ {price}  ·  Сейчас списано 0 ₽", DIM))
    else:
        items.append(
            Text(f"Проверка заняла {clock(elapsed)}  ·  Стоимость генерации ≈ {price}", DIM)
        )
    if complete and not details:
        return Align.left(Group(*items), width=min(console.width, 92))
    items.append(rule())
    checks = [("Ответы моделей", answers)]
    if experiment.get("category") == "B":
        checks.append(("Трассы метаданных", traces))
    checks.append(("Оценки с измеренным Q", measured))
    for label, count in checks:
        items.append(
            line(
                ("✓ " if count == total else "! ") + label,
                f"{count}/{total}",
                accent=GREEN if count == total else AMBER,
            )
        )
    items.append(line("Ошибки среды", str(errors), accent=AMBER if errors else GREEN))
    if paths and details:
        items.extend([rule(), Text("Файлы эксперимента", "bold")])
    for path in paths if details else ():
        path = Path(path)
        if path.is_relative_to(PRISM):
            path = path.relative_to(PRISM)
        if len(str(path)) > console.width and len(path.name) + 2 <= console.width:
            items.extend([Text(str(path.parent) + "/", DIM), Text("  " + path.name)])
        else:
            items.append(Text(str(path), DIM))
    return Align.left(Group(*items), width=min(console.width, 92))
