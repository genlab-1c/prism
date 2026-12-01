"""Совместимость команд CLI с движком оценки из harness.evaluation."""

from __future__ import annotations

import json
from pathlib import Path

from rich.table import Table

from harness import PRISM
from harness.bank.tasks import load_tasks
from harness.evaluation.orchestrate import (
    newest_auto as newest_auto,
)
from harness.evaluation.orchestrate import (
    newest_autos,
    run,
)
from harness.evaluation.orchestrate import (
    newest_experiment as newest_experiment,
)
from harness.evaluation.orchestrate import (
    newest_experiments as newest_experiments,
)
from harness.evaluation.orchestrate import (
    o_correctness_gate as o_correctness_gate,
)
from harness.evaluation.store import save_result
from harness.execute.runner import get_runner
from harness.generate.config import load_generation
from harness.ui import brand_title, console
from harness.utils.bsl import extract_code as extract_code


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
    console.print(table)


def print_leaderboard(result: dict) -> None:
    """Ранжирование моделей по Q̄ + средние по осям S·M·O·P (по модели).

    n — число оценённых прогонов (где Q измерена). Средние берутся по измеренным
    значениям оси (None — «не измерено» — в среднее не входит; нет ни одного → «—»).
    """
    axes = ("S", "M", "O", "P", "Q")
    by_model: dict[str, dict[str, list[float]]] = {}
    for t in result["tasks"]:
        for r in t["runs"]:
            s = r["scores"]
            if s.get("Q") is None:
                continue
            bucket = by_model.setdefault(t["model_name"], {a: [] for a in axes} | {"cov": []})
            for a in axes:
                if s.get(a) is not None:
                    bucket[a].append(s[a])
            cov = (r.get("detail") or {}).get("coverage") or {}
            if cov.get("applicable"):
                bucket["cov"].append(cov["measured"] / cov["applicable"])
    if not by_model:
        return

    def avg(vals: list[float], prec: int = 1) -> str:
        return f"{sum(vals) / len(vals):.{prec}f}" if vals else "—"

    table = Table(
        title="Лидерборд — средние баллы по моделям",
        title_style="bold",
        header_style="bold",
    )
    table.add_column("#", justify="right")
    table.add_column("модель")
    for col in ("S̄", "M̄", "Ō", "P̄"):
        table.add_column(col, justify="right")
    table.add_column("Q̄", justify="right", style="bold")  # ключ ранжирования
    # Q усредняет ТОЛЬКО измеренные оси, поэтому у записи с выпавшими осями он завышен.
    # Охват держит это на виду: Q̄=6 при полноте 100% и при 60% — разные утверждения.
    table.add_column("полнота", justify="right")
    table.add_column("n", justify="right")
    ranked = sorted(
        by_model.items(),
        key=lambda kv: sum(kv[1]["Q"]) / len(kv[1]["Q"]) if kv[1]["Q"] else -1.0,
        reverse=True,
    )
    for i, (name, b) in enumerate(ranked, 1):
        share = sum(b["cov"]) / len(b["cov"]) if b["cov"] else None
        table.add_row(
            str(i),
            name,
            avg(b["S"]),
            avg(b["M"]),
            avg(b["O"]),
            avg(b["P"]),
            avg(b["Q"], 2),
            f"{share:.0%}" if share is not None else "—",
            str(len(b["Q"])),
        )
    console.print(table)


# ── прогон + отчёт (зовётся из CLI: prism score) ──────────────────────────────


def print_report(result: dict, experiment_path: Path, full: bool = False) -> None:
    """Сводка по готовому L1-результату: лидерборд (всегда) + детали по --full.

    По умолчанию — только компактный лидерборд (быстро глянуть, кто впереди). full —
    добавить построчную таблицу S·M·O·P·Q (+сверка с экспертом) и срезы по тегам.
    Издание без quality-лидерборда (ранжировать нечем) → сразу детальная таблица.
    """
    is_quality = result.get("leaderboard_view") == "quality"
    if is_quality:
        print_leaderboard(result)
    if full or not is_quality:
        if is_quality:
            console.print()
        print_summary(result, experiment_path)
        console.print()
        print_funnel(result)
        console.print()
        print_tag_profiles(result)


def _print_one_leaderboard(auto_path: Path, full: bool) -> None:
    result = json.loads(auto_path.read_text(encoding="utf-8"))
    # эксперимент рядом с auto (для сверки с экспертом в --full); может и не существовать
    experiment_path = PRISM / "results" / f"{result['experiment_id']}.json"
    console.print(f"  [dim]· {auto_path.name}[/dim]\n", highlight=False)
    print_report(result, experiment_path, full=full)


def leaderboard_report(auto_path: Path | None = None, full: bool = False) -> list[Path]:
    """Мгновенная сводка из СОХРАНЁННОЙ авто-оценки L1 — без пере-исполнения в 1С.

    Без явного пути печатает свежайший лидерборд КАЖДОЙ категории (A и B, как в README),
    а не одну случайную по mtime."""
    brand_title("лидерборд")
    if auto_path is not None:
        _print_one_leaderboard(auto_path, full)
        return [auto_path]
    paths = newest_autos()
    if not paths:
        raise SystemExit("в results/auto/ нет оценок L1 — сначала запустите `prism score`")
    for i, p in enumerate(paths):
        if i:
            console.print()
        _print_one_leaderboard(p, full)
    return paths


def score_report(
    experiment_path: Path,
    edition_name: str = "core",
    out_path: Path | None = None,
    full: bool = False,
    model_keys: list[str] | None = None,
    task_ids: list[str] | None = None,
) -> Path:
    """Прогнать издание по эксперименту (пересчёт в 1С), записать L1 и напечатать сводку.

    model_keys / task_ids — оценить только эти модели / задачи: результат ДОЗАПИСЫВАЕТСЯ в
    существующий auto_l1 (непересчитанные группы берутся готовыми). Так добавляют новые
    генерации (напр. новые задачи на всех моделях), не гоняя 1С по уже посчитанному базлайну.
    """
    brand_title("оценка L1")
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
    result = run(
        experiment_path, edition_name, runner, model_names=model_names, task_ids=task_id_set
    )
    # Пока прежние отчёты читают плоский каталог, сохраняем их путь.
    if out_path and out_path.resolve() == experiment_path.resolve():
        raise ValueError("--out совпадает с исходным экспериментом")
    out_path = out_path or (PRISM / "results" / "auto" / f"{result['experiment_id']}_auto_l1.json")
    out_path, kept = save_result(result, out_path, model_names=model_names, task_id_set=task_id_set)
    if kept is not None:
        console.print(f"Сохранено прежних групп: {kept}", style="dim")

    analyzer = result["syntax_analyzer"] or "S/O вне издания или анализатор недоступен"
    console.print(
        f"  [dim]издание {result['edition']} × {experiment_path.name}[/dim]\n"
        f"  [dim]раннер {result['runner']} · синтаксис {analyzer} · "
        f"протокол L1 v{result['protocol_version']}[/dim]\n",
        highlight=False,
    )
    print_report(result, experiment_path, full=full)
    try:
        out_display = out_path.relative_to(PRISM)
    except ValueError:
        out_display = out_path  # --out вне репозитория — показываем абсолютный путь
    console.print(f"\n→ {out_display}", style="green", highlight=False)
    console.print(
        "  детали по прогонам: --full · переоткрыть без пересчёта: prism leaderboard",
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
    from harness.loaders import load_error_taxonomy
    from harness.stats.funnel import funnel

    rows = funnel(result, load_error_taxonomy())
    if not rows:
        return
    legend = "   ".join(f"[{c}]{g}[/] {b}" for b, (c, g) in _FUNNEL_STYLE.items())
    console.print("где ломается код у каждой модели (все попытки = 100%)", style="bold")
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
    console.print(table)


def print_tag_profiles(result: dict) -> None:
    """Срезы качества по тегам — по каждой модели (где модель сильнее/слабее)."""
    from harness.stats.tags import tag_profile

    tasks_by_id = {t.id: t for t in load_tasks()}
    by_model: dict[tuple, list] = {}
    for t in result["tasks"]:
        by_model.setdefault((t["model_id"], t["model_name"]), []).append(t)
    console.print(
        "── срезы по тегам (M̄ — логика, P̄ — платформа; n — задач; модель-vs-модель) ──",
        style="bold",
        highlight=False,
    )
    for (_mid, mname), groups in by_model.items():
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
        table.add_column("M̄", justify="right")
        table.add_column("P̄", justify="right")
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
        console.print(table)
