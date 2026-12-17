"""Генерация markdown лидерборда и счётных бейджей в документации.

Таблицы лидерборда и числа в бейджах — ПРОИЗВОДНЫЕ данные: их источник правды —
results/auto/<release>/*_auto_l1.json (оценки L1) + банк задач. Держать их руками = рассинхрон,
поэтому регенерируем командой `prism docs` (см. cli). Команда подменяет помеченные
регионы между `<!-- prism:KEY -->` и `<!-- /prism:KEY -->` в README.md, docs/leaderboards/<release>.md
(lb:*-регионы общие у README и страницы лидерборда сайта).

Регионы:
  badges        — счётные бейджи (задач / тест-кейсов / генераций / моделей);
  lb:a-overall  — таблица кат. A (S·M·O·Q), ранжир по Q̄;
  lb:b-overall  — таблица кат. B (S·M·O·P·Q);
  lb:a-skill    — срез M̄ по навыкам (dimension skill);
  lb:b-platform — срез P̄ по конструкциям 1С (dimension platform);
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from harness import PRISM
from harness.bank import holdout, releases
from harness.bank.tasks import load_tasks
from harness.evaluation.results import latest_auto
from harness.experiments.paths import generation_path
from harness.report.publications import read_public
from harness.stats.leaderboard import (
    combined_summaries,
    display_score,
    groups_by_model,
    model_ranks,
    model_summaries,
    ranked_models,
    runs_by_task,
    stability,
)
from harness.utils.yaml import read_yaml

AUTO = PRISM / "results" / "auto"

# короткие подписи столбцов для среза platform (skill-теги короткие — как есть)
_TAG_LABELS = {
    "виртуальная-таблица": "вирт. таблица",
    "регистр-накопления": "регистр накопл.",
    "регистр-сведений": "регистр свед.",
    "срез-последних": "срез последних",
    "табличная-часть": "таб. часть",
    "документ-движения": "движения",
    "иерархия": "иерархия",
}
_MIN_TASKS_PER_TAG = 3  # тег на 1–2 задачах — шум, в срез не выносим (см. stats/tags)


# ── чтение оценок ─────────────────────────────────────────────────────────────


def _newest_auto(category: str) -> Path | None:
    """Свежайший по mtime auto_l1 категории (experiment_<cat>_*_auto_l1.json)."""

    legacy = releases.defaults().legacy_release
    return latest_auto(AUTO, category, legacy, legacy)


def _load(category: str) -> dict | None:
    path = _newest_auto(category)
    return json.loads(path.read_text(encoding="utf-8")) if path else None


# ── рендер таблиц ──────────────────────────────────────────────────────────────


def _fmt(v: float | None, prec: int = 1) -> str:
    return "—" if v is None else f"{display_score(v, prec):.{prec}f}"


def _cell(v: float | None, is_max: bool, prec: int) -> str:
    txt = _fmt(v, prec)
    return f"**{txt}**" if (is_max and v is not None) else txt


def _heat(v: float | None) -> str:
    """Ячейка теплокарты профиля: цвет по уровню балла + число. 🟩 ≥7 · 🟨 ≥4 · 🟥 <4."""
    if v is None:
        return "—"
    emoji = "🟩" if v >= 7 else "🟨" if v >= 4 else "🟥"
    return f"{emoji} {_fmt(v)}"


def _wrap(table: str) -> str:
    """Центрируем таблицу. Атрибут `markdown` — чтобы Python-Markdown (MkDocs, расширение
    md_in_html) рендерил таблицу внутри <div>; на GitHub атрибут игнорируется."""
    return f'<div align="center" markdown>\n\n{table}\n\n</div>'


def render_overall(result: dict, category: str) -> str:
    from harness.stats.summary import model_stats

    rows = ranked_models(result)
    # Погрешность Q (полуширина 95% ДИ по задачам) — в публичной таблице называем просто
    # «± погрешность»; точный интервал и термин «ДИ» — в `prism leaderboard --full`/методичке.
    margins = {s.model_name: s.rating_margin for s in model_stats(result)}
    axes = ["S", "M", "O"] + (["P"] if category == "B" else []) + ["Q"]
    # Постфиксы O-исп/O-авто убраны — в таблице просто «O»; как именно меряется ось O
    # в каждой категории, объясняет проза страницы лидерборда.
    titles = {"S": "S", "M": "M", "O": "O", "P": "P", "Q": "Q · общий"}
    bold_axes = (
        {"M", "O", "P", "Q"} if category == "A" else {"M", "P", "Q"}
    )  # в A ось O теперь различает — выделяем
    maxes = {a: max((m[a] for _, m, _ in rows if m[a] is not None), default=None) for a in axes}
    head = "| № | Модель | " + " | ".join(titles[a] for a in axes) + " | полнота | ± погрешность |"
    sep = "|:---:|--------|" + ":---:|" * (len(axes) + 1) + ":---:|"
    out = [head, sep]
    for i, (name, m, _n) in enumerate(rows):
        cells = []
        for a in axes:
            prec = 2 if a == "Q" else 1
            is_max = a in bold_axes and m[a] is not None and abs(m[a] - maxes[a]) < 1e-9
            cells.append(_cell(m[a], is_max, prec))
        nm = f"**{name}**" if i == 0 else name
        margin = margins.get(name)
        margin_txt = f"±{_fmt(margin)}" if margin is not None else "—"
        cov = m.get("cov")
        cov_txt = f"{cov:.0%}" if cov is not None else "—"
        out.append(f"| {i + 1} | {nm} | " + " | ".join(cells) + f" | {cov_txt} | {margin_txt} |")
    return _wrap("\n".join(out))


def _dimension_tags(dimension: str) -> list[str]:
    """Порядок тегов измерения из tasks/tags.yaml."""
    doc = read_yaml(PRISM / "tasks" / "tags.yaml")
    return list(doc["dimensions"][dimension]["values"])


def render_by_tag(result: dict, dimension: str, axis: str) -> str:
    """Матрица модель × тег: среднее axis по тегам измерения (макро-среднее по задачам).

    Столбцы — теги измерения с n≥3 хотя бы у одной модели (порядок словаря). Строки —
    модели в порядке лидерборда. Жирным — максимум столбца.
    """
    from harness.stats.tags import tag_profile

    tasks_by_id = {t.id: t for t in load_tasks(release=releases.defaults().legacy_release)}
    groups = groups_by_model(result)
    profiles = {
        name: tag_profile(entries, tasks_by_id).get(dimension, {})
        for name, entries in groups.items()
    }
    order = [name for name, _, _ in ranked_models(result)]

    cols = [
        tag
        for tag in _dimension_tags(dimension)
        if max((profiles[m].get(tag, {}).get("n", 0) for m in order), default=0)
        >= _MIN_TASKS_PER_TAG
    ]
    if not cols:
        return _wrap("| Модель |\n|--------|\n| — нет тегов с достаточным n — |")

    def val(name: str, tag: str) -> float | None:
        return profiles[name].get(tag, {}).get(axis)

    labels = [_TAG_LABELS.get(tag, tag) for tag in cols]
    head = "| Модель | " + " | ".join(labels) + " |"
    sep = "|--------|" + ":---:|" * len(cols)
    out = [head, sep]
    for i, name in enumerate(order):
        cells = [_heat(val(name, tag)) for tag in cols]
        nm = f"**{name}**" if i == 0 else name
        out.append(f"| {nm} | " + " | ".join(cells) + " |")
    return _wrap("\n".join(out))


# Цветные квадраты итогов попытки (markdown не умеет ANSI — берём эмодзи).
_FUNNEL_EMOJI = {
    "решено": "🟩",
    "неверный ответ": "🟨",
    "ошибка выполнения": "🟧",
    "не компилируется": "🟥",
    "не измерено": "⬜",  # сбой окружения: вина не модели, из ряда «хорошо → плохо» выпадает
}
_FUNNEL_BAR_CELLS = 10  # ширина полосы в квадратах (каждый ≈ 10% попыток)


def _emoji_bar(buckets: dict, n: int) -> str:
    """Полоса-отсев квадратами: доли исходов, в сумме ровно на ширину полосы.

    Наибольшие остатки добивают ширину; ненулевая корзина не схлопывается в ноль."""
    from harness.stats.funnel import BUCKETS

    raw = {b: buckets[b] / n * _FUNNEL_BAR_CELLS for b in BUCKETS}
    cells = {b: int(raw[b]) for b in BUCKETS}
    cells = {b: (1 if cells[b] == 0 and buckets[b] else cells[b]) for b in BUCKETS}
    while sum(cells.values()) > _FUNNEL_BAR_CELLS:
        largest = max((b for b in BUCKETS if cells[b] > 1), key=lambda b: cells[b] - raw[b])
        cells[largest] -= 1
    short = _FUNNEL_BAR_CELLS - sum(cells.values())
    for b in sorted(BUCKETS, key=lambda b: raw[b] - int(raw[b]), reverse=True):
        if short <= 0:
            break
        cells[b] += 1
        short -= 1
    return "".join(_FUNNEL_EMOJI[b] * cells[b] for b in BUCKETS)


def render_funnel(result: dict) -> str:
    """Где ломается код у каждой модели (markdown): все попытки по итогу, не баллы.

    Полоса = 100% попыток четырьмя итогами; «решено %» впереди; самая частая поломка —
    отдельной колонкой. Ранжир по доле решённых (как печатает prism leaderboard --full).
    """
    from harness.score.metrics import load_error_taxonomy
    from harness.stats.funnel import funnel

    rows = funnel(result, load_error_taxonomy())
    head = "| Модель | решено целиком | результат всех попыток | самая частая поломка |"
    sep = "|--------|:---:|:---|:---|"
    out = [head, sep]
    for i, (name, f) in enumerate(rows):
        cause = f["cause"]
        cause_txt = f"{cause[0]} ×{cause[1]}" if cause else "—"
        solved = f"{round(f['solved'] * 100)}%"
        nm = f"**{name}**" if i == 0 else name
        solved = f"**{solved}**" if i == 0 else solved
        out.append(f"| {nm} | {solved} | {_emoji_bar(f['buckets'], f['n'])} | {cause_txt} |")
    return _wrap("\n".join(out))


def _summary_cell(solved: float | None) -> str:
    """Ячейка сводки: полоса 🟩(решено)/🟥(не решено) + процент; «не измерялось» без данных."""
    if solved is None:
        return "_не измерялось_"
    n = round(solved * 10)
    return "🟩" * n + "🟥" * (10 - n) + f" {round(solved * 100)}%"


def render_summary(results=None) -> str:
    """Места по общему Q всех попыток. Доли успешных решений показываем по категориям."""
    results = results or (_load("A"), _load("B"))
    ranks = model_ranks(combined_summaries(results))
    categories = [model_summaries(r) if r else {} for r in results]
    out = ["| № | Модель | Алгоритмика (A) | Платформа 1С (B) |", "|:---:|--------|:---|:---|"]
    for name, rank in ranks.items():
        nm = f"**{name}**" if rank == 1 else name
        a, b = [
            _summary_cell(
                rows[name]["rate"] if name in rows and rows[name]["measured"]["Q"] else None
            )
            for rows in categories
        ]
        out.append(f"| {rank} | {nm} | {a} | {b} |")
    return _wrap("\n".join(out))


# ── JSON для сайта (web/) ──────────────────────────────────────────────────────


def site_data(results=None) -> dict:
    """Все виды лидерборда одним JSON для витрины web/ — те же расчёты, что в md.

    Источник правды один (эти функции), сайт лишь рисует. Ключ — имя модели; web
    дополняет вендором/ценой/кодом. Виды: overall (S·M·O·P·Q + ±), funnel (исходы +
    причина), profile (срез по навыкам M / платформе P)."""
    from harness.score.metrics import load_error_taxonomy
    from harness.stats.funnel import funnel
    from harness.stats.summary import model_stats
    from harness.stats.tags import tag_profile

    tax = load_error_taxonomy()
    tasks_by_id = {t.id: t for t in load_tasks(release=releases.defaults().legacy_release)}

    def per_category(result: dict | None, category: str) -> dict:
        if not result:
            return {}
        axes = ["S", "M", "O"] + (["P"] if category == "B" else []) + ["Q"]
        dim = "skill" if category == "A" else "platform"
        prof_axis = "M" if category == "A" else "P"
        totals = model_summaries(result)
        margins = {s.model_name: s.rating_margin for s in model_stats(result)}
        funnels = dict(funnel(result, tax))
        groups = groups_by_model(result)

        out = {}
        for name, row in totals.items():
            if not row["measured"]["Q"]:
                continue
            m = row["scores"]
            f = funnels.get(name, {})
            prof = tag_profile(groups[name], tasks_by_id).get(dim, {})
            # На скольких задачах реально измерена ось O. Она считается только там, где код
            # дошёл до замера (у слабых моделей это единичные задачи), и среднее по двум
            # задачам рядом со средним по восемнадцати выглядит сравнимым, не будучи им, —
            # витрина обязана показать покрытие.
            out[name] = {
                **{a: m.get(a) for a in axes},
                "oN": row["measured"]["O"],
                # Доля измеренных осей из применимых. Конституция (quality_score.
                # coverage_required) требует показывать её рядом с Q везде, где Q публикуется:
                # Q усредняет только измеренное, поэтому два одинаковых балла при разной
                # полноте — разные утверждения.
                "coverage": row["coverage"],
                "margin": margins.get(name),
                "solved": row["rate"],
                "funnel": {
                    "n": f.get("n"),
                    "buckets": f.get("buckets"),
                    "cause": list(f["cause"]) if f.get("cause") else None,
                },
                "profile": {
                    tag: {"value": v.get(prof_axis), "n": v.get("n")} for tag, v in prof.items()
                },
            }
        return out

    a, b = results or (_load("A"), _load("B"))
    A, B = per_category(a, "A"), per_category(b, "B")
    names = sorted(set(A) | set(B))

    def cols(result: dict | None, dim: str) -> list[str]:
        if not result:
            return []
        groups = groups_by_model(result)
        profs = {name: tag_profile(g, tasks_by_id).get(dim, {}) for name, g in groups.items()}
        return [
            tag
            for tag in _dimension_tags(dim)
            if max((profs[m].get(tag, {}).get("n", 0) for m in profs), default=0)
            >= _MIN_TASKS_PER_TAG
        ]

    return {
        "models": [{"name": n, "A": A.get(n), "B": B.get(n)} for n in names],
        "profileCols": {"A": cols(a, "skill"), "B": cols(b, "platform")},
        "tagLabels": _TAG_LABELS,
    }


# ── бейджи ───────────────────────────────────────────────────────────────────


def _badge(label: str, value: str, color: str, alt: str) -> str:
    return f'  <img src="https://img.shields.io/badge/{label}-{value}-{color}" alt="{alt}">'


def render_badges(results=None) -> str:
    """Счётные бейджи из реальных данных (задач / тест-кейсов / генераций / моделей)."""
    tasks = load_tasks(release=releases.defaults().legacy_release)
    a = [t for t in tasks if t.category == "A"]
    b = [t for t in tasks if t.category == "B"]
    a_cases = sum(len(t.tests.tests) for t in a if t.tests)
    b_cases = 0
    for t in b:  # кат. B: число проверок внутри ПрогнатьТест() — заявленный TOTAL (Всего = N),
        p = t.dir / "tests.bsl"  # а НЕ число процедур (там ещё хелперы, а тесты — в одной функции)
        if p.exists():
            m = re.search(r"Всего\s*=\s*(\d+)", p.read_text(encoding="utf-8"))
            b_cases += int(m.group(1)) if m else 0
    cases = a_cases + b_cases

    res_a, res_b = results or (_load("A"), _load("B"))
    models = len({t["model_name"] for r in (res_a, res_b) if r for t in r["tasks"]})
    gens = 0
    last_run = ""  # дата ПОСЛЕДНЕЙ генерации (поле timestamp рулона), не из имени файла
    for r in (res_a, res_b):
        if not r:
            continue
        exp = generation_path(
            PRISM / "results", releases.defaults().legacy_release, r["experiment_id"]
        )
        if exp.exists():
            data = json.loads(exp.read_text(encoding="utf-8"))
            gens += sum(len(group["runs"]) for group in data["task_results"])
            ts = (data.get("timestamp") or "")[:10]
            if ts > last_run:
                last_run = ts

    badges = [
        _badge("задач", str(len(tasks)), "success", f"задач: {len(tasks)}"),
        _badge("тест--кейсов", str(cases), "blue", f"тест-кейсов: {cases}"),
        _badge("генераций_в_прогоне", str(gens), "blue", f"генераций: {gens}"),
        _badge("в_лидерборде", f"{models}_моделей", "blue", f"в лидерборде {models} моделей"),
    ]
    if last_run:
        # дефисы в дате экранируем как `--`: иначе shields.io примет их за разделитель label-value-color
        badges.append(
            _badge("прогон", last_run.replace("-", "--"), "informational", f"прогон: {last_run}")
        )
    return "\n".join(badges)


# ── подстановка в файлы ────────────────────────────────────────────────────────


def _replace_region(text: str, key: str, content: str) -> str:
    """Заменить содержимое между `<!-- prism:KEY -->` и `<!-- /prism:KEY -->`."""
    pat = re.compile(
        rf"(<!-- prism:{re.escape(key)} -->\n).*?(\n<!-- /prism:{re.escape(key)} -->)",
        re.DOTALL,
    )
    if not pat.search(text):
        raise SystemExit(f"в документе нет региона-маркера prism:{key}")
    return pat.sub(lambda m: m.group(1) + content + m.group(2), text)


def _write_legacy(release: str) -> list[Path]:
    """Регенерировать таблицы и бейджи в README.md и docs/leaderboards/<release>.md. Вернуть изменённые."""
    a, b = _load("A"), _load("B")
    if a is None or b is None:
        raise SystemExit("нет оценок в results/auto/ — сначала `prism score`")

    holdout.check_record(a)
    holdout.check_record(b)

    # В README держим только бейджи и краткую сводку: детальные таблицы (баллы по осям,
    # воронка, профиль) — на сайте (prism.genlab-1c.ru) и в docs/leaderboards/<release>.md, чтобы
    # README не разрастался на сотни строк.
    lb_page = PRISM / "docs" / "leaderboards" / f"{release}.md"
    if not lb_page.is_file():
        raise FileNotFoundError(f"Не найден шаблон лидерборда {lb_page}")
    readme = PRISM / "README.md"
    text = readme.read_text(encoding="utf-8")
    summary = render_summary((a, b))
    text = _replace_region(text, "badges", render_badges((a, b)))
    text = _replace_region(text, "lb:summary", summary)
    p = lb_page.read_text(encoding="utf-8")
    p = _replace_region(p, "lb:summary", summary)
    p = _replace_region(p, "lb:a-overall", render_overall(a, "A"))
    p = _replace_region(p, "lb:a-skill", render_by_tag(a, "skill", "M"))
    p = _replace_region(p, "lb:a-funnel", render_funnel(a))
    p = _replace_region(p, "lb:b-overall", render_overall(b, "B"))
    p = _replace_region(p, "lb:b-platform", render_by_tag(b, "platform", "P"))
    p = _replace_region(p, "lb:b-funnel", render_funnel(b))
    site_json = json.dumps(site_data((a, b)), ensure_ascii=False, indent=2) + "\n"
    readme.write_text(text, encoding="utf-8")
    lb_page.write_text(p, encoding="utf-8")
    changed = [readme, lb_page]

    # JSON для витрины web/ — все виды лидерборда одним файлом (web читает его).
    site = AUTO / release / "site_data.json"
    site.parent.mkdir(exist_ok=True, parents=True)
    site.write_text(site_json, encoding="utf-8")
    changed.append(site)
    return changed


def render_platform(manifest: dict, result: dict) -> str:
    """Сводка одного платформенного эксперимента по правилам общей статистики."""
    groups = groups_by_model(result)
    rows = model_summaries(result)
    ranks = model_ranks(rows)
    tasks = {g["task_id"] for g in result["tasks"] if g["runs"]}
    attempts = sum(row["attempts"] for row in rows.values())
    models = []
    for name in [*ranks, *(n for n in rows if n not in ranks)]:
        row = rows[name]
        by_task = runs_by_task(groups[name])
        stats = stability({"runs": runs} for runs in by_task.values())
        models.append(
            dict(
                name=name,
                rank=ranks.get(name),
                axes_done=row["axes_done"],
                axes_total=row["axes_total"],
                passed=row["solved"],
                attempts=row["attempts"],
                task_count=sum(bool(r) for r in by_task.values()),
                scores=[row["scores"][axis] for axis in "SMOPQ"],
                **stats,
            )
        )
    label = "Предварительные результаты" if manifest["status"] == "draft" else "Результаты"
    return _platform_page(
        manifest["title"],
        models,
        f"**{label} открытого прогона.** Задач в выборке — {len(tasks)}, "
        f"моделей — {len(rows)}, попыток — {attempts}.",
        f"Эксперимент `{result['experiment_id']}`",
    )


def render_official(manifest, public):
    lines = [
        f"# Лидерборд {manifest['title']}",
        "",
        f"Официальный рейтинг · SMOP {public['constitution_version']} · L1 {public['protocol_version']}",
        "",
        "| № | Модель | Провайдер | Инференс | Задачи | Испытания | Решения | Отказы | Лимит без кода | Решено | Принято | S | M | O | P | Q | Охват |",
        "|---:|:---|:---|:---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for rank, item in enumerate(public["models"], 1):
        row = item["all"]
        inference = item.get("inference", "—")
        if item.get("inference_status"):
            inference += f" ({item['inference_status']})"
        cells = [
            rank,
            item["model"],
            item.get("provider", "—"),
            inference,
            row["tasks"],
            row["attempts"],
        ]
        cells.extend(
            row.get(k, "—") for k in ("solutions", "refused", "token_limit", "solved", "accepted")
        )
        cells.extend(
            f"{v:.2f}" if v is not None else "—" for v in (row["scores"][a] for a in "SMOPQ")
        )
        cells.append(f"{row['axes_done']}/{row['axes_total']}" if "axes_total" in row else "—")
        lines.append("| " + " | ".join(map(str, cells)) + " |")
    lines.extend(
        [
            "",
            "Q учитывает две попытки на задачу с равными весами задач. Отказ и исчерпание лимита без кода дают нулевой вклад. Охват показывает измеренные оси SMOP из всех применимых.",
            "",
        ]
    )
    return "\n".join(lines)


def render_pilot(manifest: dict, snapshot: dict) -> str:
    """Закреплённая сводка содержит только публичные показатели моделей."""
    if snapshot["release"] != manifest["id"] or manifest["status"] != "draft":
        raise ValueError("Сводка пилота не соответствует выпуску")
    models = snapshot["models"]
    if not models or len({m["name"] for m in models}) != len(models):
        raise ValueError("В сводке пилота нет моделей или повторяются имена")
    for rank, row in enumerate(models, 1):
        if not (
            row["rank"] == rank
            and row["task_count"] == snapshot["task_count"]
            and 0 <= row["passed"] <= row["attempts"]
            and row["task_count"] <= row["attempts"]
            and len(row["paired"]) == 3
            and sum(row["paired"]) == row["pairs"]
            and row["pairs"] <= row["task_count"]
            and row["pairs"] <= row["attempts"] - row["task_count"]
            and len(row["scores"]) == 5
            and all(v is None or 0 <= v <= 10 for v in row["scores"])
            and 0 <= row["axes_done"] <= row["axes_total"] <= 4 * row["attempts"]
        ):
            raise ValueError(f"Несогласованные показатели пилота для {row['name']}")
    attempts = sum(m["attempts"] for m in models)
    tokens = sum(m["tokens"] for m in models)
    intro = (
        f"**Первые результаты · {snapshot['date']}**\n\n"
        f"Задач — {snapshot['task_count']} · моделей — {len(models)} · генераций — {attempts} · "
        f"токенов — {tokens:,}".replace(",", " ")
    )
    return _platform_page(
        manifest["title"],
        models,
        intro,
        "Пилотная выборка. Для сравнения использованы одни и те же задачи. "
        "Число попыток у моделей различается.",
    )


def _platform_page(title, models, intro, source):
    lines = [
        f"# Лидерборд {title}",
        "",
        intro,
        "",
        "| № | Модель | Задачи | Успешные попытки | Успех во всех повторах | ΔQ | S | M | O | P | Q | Охват |",
        "|---:|:---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in models:
        repeated = f"{row['paired'][0]}/{row['pairs']}" if row["pairs"] else "—"
        solved, count = row["passed"], row["attempts"]
        percent = f"{display_score(100 * solved / count, 1):g}".replace(".", ",") if count else ""
        success = f"{solved}/{count} ({percent}%)" if count else "—"
        cells = [
            str(row["rank"] or "—"),
            row["name"].replace("|", r"\|").replace("\n", " "),
            str(row["task_count"]),
            success,
            repeated,
            _fmt(row["spread"], 2),
            *[_fmt(score, 2) for score in row["scores"]],
            f"{row['axes_done']}/{row['axes_total']}" if row["axes_total"] else "—",
        ]
        lines.append("| " + " | ".join(cells) + " |")
    lines += [
        "",
        "- **Успешные попытки** — решения с M = 10 и измеренным Q среди всех попыток.",
        "- **Успех во всех повторах** — задачи, решённые каждый раз, среди задач "
        "с двумя или более измеренными Q.",
        "- **ΔQ** — среднее абсолютное расхождение Q по всем парам повторов внутри задачи, "
        "затем среднее по задачам с повторами.",
        "- **Охват** — число измеренных осей SMOP из всех применимых во всех попытках.",
        "- **Q** — среднее измеренных Q отдельных попыток. Места определены до округления. "
        "Прочерк означает, что для показателя недостаточно данных.",
        "",
        f"{source} · [Все выпуски](../leaderboard.md)",
        "",
    ]
    return "\n".join(lines)


def write(release: str | None = None, *, all_releases: bool = False) -> list[Path]:
    """Публичные таблицы строятся только по открытым результатам своего выпуска."""
    if holdout.current() != "open":
        raise ValueError("Для публичных таблиц нужен открытый раздел")
    if all_releases and release:
        raise ValueError("Выберите либо один выпуск, либо все выпуски")
    config = releases.defaults()
    selected = (
        releases.registered()
        if all_releases
        else [releases.manifest(PRISM, release or config.default_release)]
    )
    changed = []
    for manifest in selected:
        key = manifest["id"]
        if key == config.legacy_release:
            changed.extend(_write_legacy(key))
            continue
        if manifest.get("category") != "B":
            raise ValueError(f"Нет шаблона лидерборда для {key}")
        pilot = AUTO / key / "pilot_summary.json"
        public = read_public(PRISM / "results", key) if manifest["status"] != "draft" else None
        if public:
            page = render_official(manifest, public)
        elif manifest["status"] != "draft":
            page = (
                f"# Лидерборд {manifest['title']}\n\nОфициальные результаты пока не опубликованы.\n"
            )
        elif pilot.is_file():
            page = render_pilot(manifest, json.loads(pilot.read_text(encoding="utf-8")))
        else:
            source = latest_auto(AUTO, "B", key, config.legacy_release)
            if source is None:
                if all_releases:
                    continue
                raise SystemExit(f"Нет оценок для {key}")
            result = json.loads(source.read_text(encoding="utf-8"))
            holdout.check_record(result)
            page = render_platform(manifest, result)
        path = PRISM / "docs" / "leaderboards" / f"{key}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(page, encoding="utf-8")
        changed.append(path)
    return changed
