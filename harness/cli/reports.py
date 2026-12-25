"""Таблицы и команды оценки в терминале."""

from __future__ import annotations

import json
import time
from pathlib import Path

from rich.table import Table
from rich.text import Text

from harness import PRISM
from harness.bank import holdout
from harness.bank.tasks import load_tasks
from harness.cli.progress.score import ScoreProgress, completion
from harness.cli.theme import ACCENT, AXES, DIM, GREEN, data_table, output
from harness.cli.ui import brand_title, console
from harness.evaluation.orchestrate import release_of, run
from harness.evaluation.protocol import summarize
from harness.evaluation.results import auto_directory, generation_path
from harness.evaluation.store import save_result
from harness.execute.runner import get_runner
from harness.experiments.paths import is_run, journal
from harness.generate.config import load_generation
from harness.stats.leaderboard import display_score, groups_by_model, ranked_models

# ── сводка и сверка с экспертом ───────────────────────────────────────────────


def _expert_index(experiment_path: Path) -> dict[tuple, dict]:
    """{(task_id, model_id, run_index): scores} из экспертного файла, если он есть."""
    exp_dir = experiment_path.parent / "evaluations"
    matches = sorted(exp_dir.glob(f"{experiment_path.stem}_expert_*.json"))
    if not matches:
        return {}
    doc = json.loads(matches[0].read_text(encoding="utf-8"))
    idx = {}
    for t in doc["tasks"]:
        for r in t["runs"]:
            idx[(t["task_id"], t["model_id"], r["run_index"])] = r["scores"]
    return idx


def _fmt(v) -> str:
    return "—" if v is None else str(v)


def print_summary(result: dict, experiment_path: Path) -> None:
    expert = _expert_index(experiment_path)
    table = Table(header_style="bold", row_styles=["", "dim"])
    table.add_column("задача")
    table.add_column("модель")
    for axis in ("S", "M", "O", "P"):
        table.add_column(axis, justify="right")
    table.add_column("Q", justify="right", style="bold")  # Q — итог, выделяем колонкой
    if expert:
        for col in ("S·эксп", "M·эксп", "Q·эксп"):
            table.add_column(col, justify="right")
        table.add_column("M-детали")
    for t in result["tasks"]:
        model = t["model_name"][:16]
        for r in t["runs"]:
            s = r["scores"]
            row = [
                t["task_id"],
                model,
                _fmt(s["S"]),
                _fmt(s["M"]),
                _fmt(s["O"]),
                _fmt(s["P"]),
                _fmt(s["Q"]),
            ]
            if expert:
                e = expert.get((t["task_id"], t["model_id"], r["run_index"]), {})
                md = r["detail"].get("M", {})
                m_info = (
                    f"{md.get('passed', '')}/{md.get('total', '')}"
                    if md.get("total")
                    else md.get("reason", "")
                )
                row += [_fmt(e.get("S")), _fmt(e.get("M")), _fmt(e.get("Q")), m_info]
            table.add_row(*row)
    output(console, table)


def print_leaderboard(result: dict) -> None:
    table = leaderboard_table(result)
    if table is not None:
        output(console, table)


def leaderboard_table(result: dict) -> Table | None:
    """Ранжирование моделей по Q + средние по осям S·M·O·P (по модели).

    n — число оценённых прогонов (где Q измерена). Средние берутся по измеренным
    значениям оси (None — «не измерено» — в среднее не входит; нет ни одного → «—»).
    """
    return ranked_table(ranked_models(result))


def ranked_table(ranked, *, offset=0, pilot=False):
    if not ranked:
        return None

    def fmt(v, prec=1):
        return "—" if v is None else f"{display_score(v, prec):.{prec}f}"

    compact = console.width < (72 if console.is_terminal else 68)
    table = data_table(title="Лидерборд · средние баллы", expand=True)
    table.add_column("#", justify="right", style=DIM, no_wrap=True)
    table.add_column("Модель", ratio=1)
    if not compact:
        for col, color in AXES.items():
            table.add_column(col, justify="right", header_style="bold " + color, no_wrap=True)
    table.add_column("Q", justify="right", style="bold " + GREEN, no_wrap=True)
    if not compact:
        table.add_column("Полнота", justify="right", style=DIM, no_wrap=True)
        table.add_column("Попытки" if pilot else "n", justify="right", style=DIM, no_wrap=True)
    for i, (name, b, count) in enumerate(ranked, offset + 1):
        share = b["cov"]
        if compact:
            coverage = f"{share:.0%}" if share is not None else "—"
            details = Text(name, "bold")
            for axis, color in AXES.items():
                details.append("\n" if axis in "SO" else "  ")
                details.append(axis + " ", color)
                details.append(fmt(b[axis]), "default")
            details.append(f"\nПолнота {coverage} · {'попыток' if pilot else 'n'} {count}", DIM)
            table.add_row(str(i), details, fmt(b["Q"], 2))
            continue
        table.add_row(
            str(i),
            Text(name, "bold " + ACCENT if i == 1 else "default"),
            fmt(b["S"]),
            fmt(b["M"]),
            fmt(b["O"]),
            fmt(b["P"]),
            fmt(b["Q"], 2),
            f"{share:.0%}" if share is not None else "—",
            str(count),
        )
    return table


def print_comparison(result: dict) -> None:
    if not result.get("release"):
        return
    policy = (result.get("audit") or {}).get("accepted_min_o")
    if policy is None:
        return
    table = Table(title="Стадии проверки · число попыток", expand=False)
    for label in (
        "Модель",
        "Всего",
        "Сборка",
        "Запуск",
        "БД",
        "Решено",
        "Принято",
        "n S/M/O/P",
        "Охват",
    ):
        table.add_column(label)
    comparison = result.get("comparison") or summarize(result["tasks"], min_o=policy)
    for row in comparison.values():
        table.add_row(
            row["name"],
            *(str(row[k]) for k in ("runs", "compiled", "executed", "db", "solved", "accepted")),
            "/".join(map(str, row["axis_n"].values())),
            f"{row['measured']}/{row['applicable']}",
        )
    output(console, table)
    console.print(
        f"Решено при M=10. Принято при M=P=10 и O≥{policy}, если O применима.", style="dim"
    )


def print_report(result: dict, experiment_path: Path, full: bool = False) -> None:
    """Сводка по готовому L1-результату: лидерборд (всегда) + детали по --full.

    По умолчанию — только компактный лидерборд (быстро глянуть, кто впереди). full —
    добавить построчную таблицу S·M·O·P·Q (+сверка с экспертом) и срезы по тегам.
    Издание без quality-лидерборда (ранжировать нечем) → сразу детальная таблица.
    """
    is_quality = result.get("leaderboard_view") == "quality"
    if is_quality:
        print_leaderboard(result)
    _report_details(result, experiment_path, full)


def _report_details(result, experiment_path, full):
    is_quality = result.get("leaderboard_view") == "quality"
    print_comparison(result)
    if full or not is_quality:
        if is_quality:
            console.print()
        print_summary(result, experiment_path)
        console.print()
        print_funnel(result)
        console.print()
        print_tag_profiles(result)


def _print_one_leaderboard(board, full: bool) -> None:
    console.print(f"  {board.name} · {board.info}", style="bold", markup=False)
    if board.publication:
        data = board.publication
        console.print(
            f"  SMOP {data['constitution_version']} · L1 {data['protocol_version']}", markup=False
        )
    if board.path:
        console.print(f"  {board.path.name}", style="dim", markup=False)
    table = ranked_table(board.ranking, pilot=board.pilot)
    if table is not None:
        output(console, table)
    if board.publication:
        for item in board.publication["models"]:
            values = item["all"]
            if item.get("provider"):
                console.print(
                    f"  {item['model']} · провайдер {item['provider']} · инференс {item['inference']} ({item['inference_status']})",
                    markup=False,
                )
            if "solutions" in values:
                console.print(
                    f"  {item['model']} · испытаний {values['attempts']} · ответов {values['solutions']} · отказов {values['refused']} · лимит без кода {values['token_limit']} · решено {values['solved']} · принято {values['accepted']}",
                    markup=False,
                )
    if board.record is not None:
        result = board.record
        path = generation_path(
            holdout.storage(PRISM) / "results", release_of(result), result["experiment_id"]
        )
        _report_details(result, path, full)


def leaderboard_report(
    auto_path: Path | None = None, full: bool = False, release: str | None = None, *, machine=False
) -> list[Path]:
    """Один набор оценок для терминала и JSON. Явный путь исключает остальные таблицы."""
    from harness.bank import releases
    from harness.cli.output import emit
    from harness.stats.boards import boards

    if not auto_path and not release:
        release = releases.defaults().default_release
    selected = boards(release, experiment=auto_path)
    if (
        not selected
        and not auto_path
        and releases.manifest(PRISM, release)["status"] == "collecting"
    ):
        if machine:
            emit(dict(boards=[], status="collecting"), True)
        else:
            print("Банк наполняется. Оценок L1 пока нет.")
        return []
    if not selected:
        raise SystemExit("Нет оценок L1 для этого выпуска. Сначала выполните prism score")
    if machine:
        rows = []
        for board in selected:
            row = dict(
                name=board.name,
                tasks=board.tasks,
                pilot=board.pilot,
                ranking=[dict(model=m, scores=s, attempts=n) for m, s, n in board.ranking],
            )
            if board.publication:
                row["publication"] = board.publication
            if board.path:
                row["source"] = board.path.name
            if full and board.record is not None:
                row["details"] = board.record["tasks"]
            rows.append(row)
        emit(dict(boards=rows), True)
    else:
        brand_title("лидерборд")
        for board in selected:
            _print_one_leaderboard(board, full)
    return [b.path for b in selected if b.path]


def score_report(
    experiment_path: Path,
    edition_name: str = "core",
    out_path: Path | None = None,
    full: bool = False,
    model_keys: list[str] | None = None,
    task_ids: list[str] | None = None,
    *,
    machine: bool = False,
    concurrency: int | None = None,
) -> Path:
    """Прогнать издание по эксперименту (пересчёт в 1С), записать L1 и напечатать сводку.

    model_keys / task_ids — оценить только эти модели / задачи: результат ДОЗАПИСЫВАЕТСЯ в
    существующий auto_l1 (непересчитанные группы берутся готовыми). Так добавляют новые
    генерации (напр. новые задачи на всех моделях), не гоняя 1С по уже посчитанному базлайну.
    """
    if out_path and out_path.resolve() == experiment_path.resolve():
        raise ValueError("--out совпадает с исходным экспериментом. Выберите другой файл")
    started = time.monotonic()
    brand_title("оценка L1 · проверка окружения")
    runner = get_runner()
    if not runner.available():
        console.print(
            f"  [yellow]●[/yellow] раннер {runner.name} недоступен: {runner.unavailable_reason()}",
            highlight=False,
        )
        console.print(
            "    ось M выйдет «не измерена» (score=None) для всех кандидатов.", style="dim"
        )

    model_names = None
    if model_keys:  # ключи каталога → ИМЕНА моделей (id привязан к каналу и не стабилен)
        catalog = load_generation().models
        model_names = {catalog[k].name for k in model_keys if k in catalog}
        unknown = [k for k in model_keys if k not in catalog]
        if unknown:
            console.print(
                f"  [yellow]●[/yellow] нет в каталоге, пропущены: {', '.join(unknown)}",
                highlight=False,
            )
        if not model_names:
            raise SystemExit("ни одной известной модели в --models")

    task_id_set = set(task_ids) if task_ids else None
    experiment = json.loads(experiment_path.read_text(encoding="utf-8"))
    holdout.check_record(experiment)
    if holdout.current() != "open":
        base = holdout.storage(PRISM) / "results"
        holdout.inside(base, experiment_path)
        if out_path:
            holdout.inside(base, out_path)
    events = (
        out_path
        or auto_directory(holdout.storage(PRISM) / "results" / "auto", release_of(experiment))
        / experiment_path.name
    ).with_suffix(".score.events.jsonl")
    if not out_path and is_run(experiment_path):
        events = journal(experiment_path, "score.events")
    result = run(
        experiment_path,
        edition_name,
        runner,
        model_names=model_names,
        task_ids=task_id_set,
        event_path=events,
        progress_factory=None if machine else ScoreProgress,
        concurrency=concurrency,
    )
    n_new = len(result["tasks"])
    out_path, previous_count = save_result(
        result, out_path, model_names=model_names, task_id_set=task_id_set
    )
    if machine:
        return out_path
    if previous_count is not None:
        console.print(
            f"дозапись в {out_path.name}: пересчитано групп {n_new}, "
            f"сохранено прежних {previous_count}\n",
            style="dim",
            highlight=False,
        )

    experiment = json.loads(experiment_path.read_text(encoding="utf-8"))
    analyzer = result["syntax_analyzer"] or "S/O вне издания или анализатор недоступен"
    console.print(
        f"  [dim]издание {result['edition']} × {experiment_path.name}[/dim]\n"
        f"  [dim]раннер {result['runner']} · синтаксис {analyzer} · "
        f"протокол L1 v{result['protocol_version']}[/dim]\n",
        highlight=False,
    )
    if full or result.get("leaderboard_view") != "quality":
        print_summary(result, experiment_path)
        print_funnel(result)
        print_tag_profiles(result)
    print_comparison(result)
    paths = [
        path.relative_to(PRISM) if path.is_relative_to(PRISM) else path
        for path in (experiment_path, out_path, events)
    ]
    output(
        console,
        completion(
            experiment,
            result,
            time.monotonic() - started,
            paths,
            bool(model_keys or task_ids),
        ),
    )
    console.print(
        "  детали по прогонам: --full · переоткрыть без пересчёта: prism leaderboard"
        + (
            f" --release {result['release']} --split {holdout.current()}"
            if result.get("release")
            else ""
        ),
        style="dim",
        highlight=False,
    )
    return out_path


# Исходы воронки от лучшего к худшему. Цвет + символ-градиент (█▓▒░): полоса читается
# и в монохроме (solid = хорошо, бледный = плохо), цвет не несёт смысл в одиночку.
_FUNNEL_STYLE = {
    "решено": ("green", "█"),
    "неверный ответ": ("yellow", "▓"),
    "ошибка выполнения": ("dark_orange3", "▒"),
    "не компилируется": ("red", "░"),
    # Сбой окружения — не место модели в ряду «хорошо → плохо», это отсутствие замера.
    # Поэтому нейтральный серый и отдельный символ, а не край градиента.
    "не измерено": ("grey50", "·"),
}
_FUNNEL_BAR_WIDTH = 20


def _funnel_bar(buckets: dict, n: int) -> str:
    """Полоса-отсев: доли исходов символами █▓▒░ в цвете, в сумме на всю ширину.

    Наибольшие остатки добивают ширину ровно до W, ненулевая корзина не схлопывается
    в ноль (иначе редкий, но реальный исход исчезал бы)."""
    from harness.stats.funnel import BUCKETS

    raw = {b: buckets[b] / n * _FUNNEL_BAR_WIDTH for b in BUCKETS}
    widths = {b: int(raw[b]) for b in BUCKETS}
    widths = {b: (1 if widths[b] == 0 and buckets[b] else widths[b]) for b in BUCKETS}
    short = _FUNNEL_BAR_WIDTH - sum(widths.values())
    for b in sorted(BUCKETS, key=lambda b: raw[b] - int(raw[b]), reverse=True):
        if short <= 0:
            break
        widths[b] += 1
        short -= 1
    return "".join(
        f"[{_FUNNEL_STYLE[b][0]}]{_FUNNEL_STYLE[b][1] * widths[b]}[/]" for b in BUCKETS if widths[b]
    )


def print_funnel(result: dict) -> None:
    """Где ломается код у каждой модели — все попытки по итогу (а не сколько баллов).

    Полоса = все попытки, поделённые на 4 итога: решено / неверный ответ (код отработал,
    но результат не тот) / ошибка выполнения (упал при запуске или работе) / не
    компилируется. В сумме всегда 100%. «самая частая поломка» — что чинить первым.
    Атрибуция к корню: итог считается там, где прогон ВПЕРВЫЕ сломался, без двойного счёта.
    """
    from harness.score.metrics import load_error_taxonomy
    from harness.stats.funnel import funnel

    rows = funnel(result, load_error_taxonomy())
    if not rows:
        return
    legend = "   ".join(f"[{c}]{g}[/] {b}" for b, (c, g) in _FUNNEL_STYLE.items())
    output(console, "где ломается код у каждой модели (все попытки = 100%)", style="bold")
    console.print(f"  {legend}", highlight=False)
    table = Table(header_style="bold", title_justify="left")
    table.add_column("модель", no_wrap=True)
    table.add_column("решено", justify="right", style="bold green")  # ключевое число — вперёд
    table.add_column("результат попыток", width=_FUNNEL_BAR_WIDTH, no_wrap=True)
    table.add_column("самая частая поломка")  # последняя — может переноситься без вреда
    table.add_column("n", justify="right")

    for name, f in rows:
        cause = f["cause"]
        cause_txt = f"{cause[0]} ×{cause[1]}" if cause else "—"
        table.add_row(
            name,
            f"{round(f['solved'] * 100)}%",
            _funnel_bar(f["buckets"], f["n"]),
            cause_txt,
            str(f["n"]),
        )
    output(console, table)


def print_tag_profiles(result: dict) -> None:
    """Срезы качества по тегам — по каждой модели (где модель сильнее/слабее)."""
    from harness.stats.tags import tag_profile

    tasks_by_id = {t.id: t for t in load_tasks(release=release_of(result) or None)}
    console.print(
        "── срезы по тегам (M — логика, P — платформа; n — задач; модель-vs-модель) ──",
        style="bold",
        highlight=False,
    )
    for mname, groups in groups_by_model(result).items():
        prof = tag_profile(groups, tasks_by_id)
        if not prof:
            continue
        table = Table(  # одна таблица на модель; измерения разделены секциями
            title=f"профиль по тегам — {mname}",
            title_style="bold",
            title_justify="left",
            header_style="bold",
        )
        table.add_column("измерение")
        table.add_column("тег")
        table.add_column("M", justify="right")
        table.add_column("P", justify="right")
        table.add_column("n", justify="right")
        for di, dim in enumerate(sorted(prof)):
            if di:
                table.add_section()
            rows = sorted(prof[dim].items(), key=lambda kv: (-(kv[1].get("M") or -1), kv[0]))
            for ti, (tag, row) in enumerate(rows):
                m = "—" if row.get("M") is None else f"{row['M']:.1f}"
                p = "—" if row.get("P") is None else f"{row['P']:.1f}"
                low = row["n"] < 3  # тег на 1–2 задачах — шум; гасим строку и метим ⚠
                table.add_row(
                    dim if ti == 0 else "",
                    tag,
                    m,
                    p,
                    f"{row['n']} ⚠" if low else str(row["n"]),
                    style="dim" if low else None,
                )
        output(console, table)
