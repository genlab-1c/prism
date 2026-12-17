"""Проверка целостности бенчмарка (prism check): контракты + задания + эталоны.

Три уровня, от дешёвого к дорогому:
 1. Контракты метрики — конституция/протокол/издания/генерация грузятся и
    согласованы между собой (оси, шкала, банды, веса, белый список скореров).
 2. Контракты заданий — каждая задача валидна; у исполнимых есть тесты и паттерны
    entry point; задачи без тестов помечаются (pending), это не ошибка.
 3. Когерентность эталонов — самый сильный инвариант: canonical.bsl каждой задачи
    ПРОХОДИТ свои же скрытые тесты на 100%. Разом валидирует и тесты, и эталон.
    Требует OneScript; нет инструмента → срез пропускается (skip), не падает.

Плюс срез доступности инструментов по осям (oscript / BSL LS+java).

run_checks() возвращает (секции, ok). ok=False, если есть хоть один FAIL
(нарушенный контракт или эталон, не прошедший свои тесты). Печать — в cli.py.
"""

from __future__ import annotations

import os
import re
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from harness.execute import bsl_ls
from harness.execute.onec import runner as onec
from harness.execute.runner import get_runner
from harness.generate.adapters.registry import REASONING_EFFORTS
from harness.generate.pricing import load_pricing
from harness.loaders import (
    PRISM,
    load_constitution,
    load_edition,
    load_generation,
    load_protocol_l1,
    load_tags_vocab,
    load_tasks,
)
from harness.report import catalog
from harness.score.meaning import score_m
from harness.score.optimization_b_exec import score_o_b_exec
from harness.score.optimization_exec import score_o_exec
from harness.score.quality import SCORER_TO_AXIS
from harness.score.syntax import score_s
from harness.ui import progress_bar

# Якорная проверка оси O (кат. A): baseline мерится лишь на «медленный», точное число не нужно —
# короткий лимит на размер, иначе патологический O(n²)-якорь ждёт полные 60с на большом входе.
ANCHOR_O_TIMEOUT_S = 30

# Статусы пунктов: ok — норма; warn — деградация (не ошибка); fail — нарушение; skip — не проверяли
Item = tuple[str, str]  # (status, text)
Section = dict  # {"title": str, "items": list[Item]}


def run_checks(
    only: set[str] | None = None, category: str | None = None
) -> tuple[list[Section], bool]:
    """Контракты + задания всегда (дёшево); прогон эталонов в песочнице (дорого)
    можно сузить: only — id задач, category — A|B. Это экспресс-режим под итерации
    над одной задачей (prism check --task B15), чтобы не ждать все эталоны."""
    sections = [
        _check_contracts(),
        _check_tasks(),
        _check_canonicals(only, category),
        _check_instruments(),
    ]
    ok = not any(st == "fail" for s in sections for st, _ in s["items"])
    return sections, ok


# ── 1. контракты метрики ─────────────────────────────────────────────────────


def _check_contracts() -> Section:
    items: list[Item] = []
    try:
        const = load_constitution()
        proto = load_protocol_l1()
        gen = load_generation()
    except Exception as e:  # noqa: BLE001 — показываем как fail
        return {"title": "Контракты метрики", "items": [("fail", f"загрузка: {e}")]}

    items.append(
        ("ok", f"конституция v{const.version}: оси {list(const.axes)}, шкала {const.valid_scores}")
    )

    if set(proto.axes) == set(const.axes):
        items.append(("ok", f"протокол L1 v{proto.version}: оси совпадают с конституцией"))
    else:
        items.append(("fail", f"оси протокола {set(proto.axes)} ≠ конституции {set(const.axes)}"))

    for axis in proto.axes:
        scoring = proto.scoring(axis)
        if not {r.score for r in scoring.table} <= set(const.valid_scores):
            items.append(("fail", f"ось {axis}: балл в scoring.table вне шкалы"))
        if scoring.direction not in {"lower_is_better", "higher_is_better"}:
            items.append(("fail", f"ось {axis}: неизвестное direction {scoring.direction!r}"))
        if not set(proto.reachable(axis)) <= set(const.valid_scores):
            items.append(("fail", f"ось {axis}: достижимые баллы вне шкалы"))
    weights = proto.o_weights()
    if weights and all(w > 0 for w in weights.values()):
        items.append(("ok", f"ось O: white_list ({len(weights)} кодов), все веса > 0"))
    else:
        items.append(("fail", "ось O: пустой или неположительный white_list"))

    # издания: их скореры — из известных
    for path in sorted((PRISM / "editions").glob("*.yaml")):
        ed = load_edition(path.stem)
        unknown = set(ed.scorers) - set(SCORER_TO_AXIS)
        if unknown:
            items.append(("fail", f"издание {ed.name}: неизвестные скореры {unknown}"))
        else:
            items.append(("ok", f"издание {ed.name}: scorers {ed.scorers} ✓"))

    # генерация: числовые параметры покрывают каталог моделей
    if set(gen.params.get("model_params", {})) == set(gen.models):
        items.append(("ok", f"генерация: параметры покрывают все {len(gen.models)} моделей"))
    else:
        items.append(("fail", "генерация: params не покрывают каталог моделей"))

    # генерация: у каждой модели каталога указан класс весов (open/proprietary) —
    # он тянется в датасет PRISM-SMOP как model_class; хардкода классов в коде нет
    bad_weights = sorted(
        k for k, m in gen.models.items() if m.weights not in ("open", "proprietary")
    )
    if bad_weights:
        items.append(
            (
                "fail",
                f"генерация: не проставлен weights (open/proprietary) у моделей — {bad_weights}",
            )
        )
    else:
        items.append(("ok", f"генерация: класс весов проставлен у всех {len(gen.models)} моделей"))

    # генерация: у каждой модели указана дата релиза (провенанс, тянется в датасет)
    no_release = sorted(k for k, m in gen.models.items() if not m.released)
    if no_release:
        items.append(("fail", f"генерация: не указан released у моделей — {no_release}"))
    else:
        items.append(("ok", f"генерация: дата релиза проставлена у всех {len(gen.models)} моделей"))

    # генерация: уровень рассуждений — из закрытого набора. Опечатка иначе уехала бы в тело
    # запроса и вернулась 400-й уже на платном прогоне.
    bad_effort = sorted(
        f"{k}={m.access.reasoning_effort!r}"
        for k, m in gen.models.items()
        if m.access.reasoning_effort and m.access.reasoning_effort not in REASONING_EFFORTS
    )
    if bad_effort:
        items.append(
            (
                "fail",
                f"генерация: недопустимый reasoning_effort — {bad_effort}; "
                f"допустимо {list(REASONING_EFFORTS)}",
            )
        )

    # генерация: id моделей уникальны. На паре (task_id, model_id) держится ВЕСЬ скоринг
    # (orchestrate: имена файлов BSL LS, каталоги work/, группы auto_l1) — дубль склеил бы
    # две записи каталога в одну строку лидерборда, молча.
    dup_ids = sorted(i for i, n in Counter(m.id for m in gen.models.values()).items() if n > 1)
    if dup_ids:
        items.append(
            ("fail", f"генерация: дубль id в каталоге — {dup_ids} (ключ скоринга не уникален)")
        )

    # цены: у каждой модели каталога есть тариф, и нет тарифов-сирот
    # (гейт против рассинхрона pricing.yaml ↔ models.yaml — цена не влияет на баллы, но врёт в витрине)
    try:
        pricing = load_pricing()
        model_ids = {m.id for m in gen.models.values()}
        no_price = sorted(mid for mid in model_ids if not pricing.known(mid))
        orphans = sorted(set(pricing.prices) - model_ids)
        if no_price:
            items.append(("fail", f"цены: модели без тарифа в pricing.yaml — {no_price}"))
        if orphans:
            items.append(("fail", f"цены: тариф-сирота (нет такой модели в каталоге) — {orphans}"))
        if not no_price and not orphans:
            items.append(
                (
                    "ok",
                    f"цены: тариф есть у всех {len(model_ids)} моделей, сирот нет (as_of {pricing.as_of})",
                )
            )
    except Exception as e:  # noqa: BLE001 — битый pricing.yaml показываем как fail, а не роняем check
        items.append(("fail", f"цены: pricing.yaml не загрузился — {e}"))
    return {"title": "Контракты метрики", "items": items}


# ── 2. контракты заданий ─────────────────────────────────────────────────────


def _check_tasks() -> Section:
    items: list[Item] = []
    try:
        tasks = load_tasks()
        vocab = load_tags_vocab()
    except Exception as e:  # noqa: BLE001
        return {"title": "Контракты заданий", "items": [("fail", f"загрузка задач/тегов: {e}")]}

    items.append(("ok", f"загружено задач: {len(tasks)} ({', '.join(t.id for t in tasks)})"))
    items.append(("ok", f"словарь тегов v{vocab.version}: измерения {list(vocab.dimensions)}"))
    untagged = [t.id for t in tasks if not t.tags]
    if untagged:
        items.append(("warn", f"без тегов (нет срезов анализа): {', '.join(untagged)}"))
    for t in tasks:
        if t.category not in {"A", "B"}:
            items.append(("fail", f"{t.id}: недопустимая категория {t.category!r}"))
        tag_errors = vocab.validate_task_tags(t.tags, t.category)
        for err in tag_errors:
            items.append(("fail", f"{t.id}: теги — {err}"))
        if t.category == "B":
            items.extend(_check_task_b(t))
            continue
        if not (t.entry_point and t.signature and t.prompt):
            items.append(
                ("fail", f"{t.id}: пустое обязательное поле (entry_point/signature/prompt)")
            )
        if t.testable:
            if not t.tests.entry_point_patterns:
                items.append(("fail", f"{t.id}: есть тесты, но нет entry_point_patterns"))
            bad = [i for i, c in enumerate(t.tests.tests) if "args" not in c or "expected" not in c]
            if bad:
                items.append(("fail", f"{t.id}: кейсы без args/expected: {bad}"))
            else:
                items.append(("ok", f"{t.id}: {len(t.tests.tests)} тест-кейсов, паттерны заданы"))
        else:
            reason = f" ({t.m_testing})" if t.m_testing else ""
            items.append(("warn", f"{t.id}: без скрытых тестов — ось M не исполнима{reason}"))

    # видимый банк задач (tasks/README.md) не должен отставать от task.yaml
    if catalog.is_current():
        items.append(("ok", "банк задач (tasks/README.md) актуален"))
    else:
        items.append(("fail", "банк задач (tasks/README.md) устарел — пересоберите: prism tasks"))
    return {"title": "Контракты заданий", "items": items}


def _check_task_b(t) -> list[Item]:
    """Контракт B-задачи: prompt + паттерны + полный комплект исполнения."""
    items: list[Item] = []
    if not (t.prompt and t.entry_point_patterns):
        items.append(("fail", f"{t.id}: пустое обязательное поле (prompt/entry_point_patterns)"))
    missing = [
        f for f in ("config_spec.yaml", "fixtures.yaml", "tests.bsl") if not (t.dir / f).exists()
    ]
    if missing:
        items.append(("warn", f"{t.id}: нет {', '.join(missing)} — исполнение B не собрано"))
    else:
        items.append(("ok", f"{t.id}: комплект B (спека базы, фикстуры, проверки) на месте"))
        items += _check_error_text_intact(t)
    return items


# Обрезка текста исключения в tests.bsl. Служебный префикс 1С
# «{ОбщийМодуль.КодКандидата.Модуль(NN)}: Ошибка при вызове метода контекста (…): »
# занимает около 85 символов, поэтому Лев(ОписаниеОшибки(), 100) режет ровно там, где
# начинается сам текст ошибки, и платформенный маркер теряется — балл P завышается.
# Наблюдалось на B3 и B5: 15 сегментов корпуса, минимум у двух маркер срезан посередине
# («Ошибка при вызове ме», «{Общи»). Харнесс лог и так хранит целиком (LOG_LIMIT).
_TRUNCATED_ERROR_RE = re.compile(
    r"\b(?:Лев|Left|Сред|Mid)\s*\(\s*ОписаниеОшибки\s*\(\s*\)", re.IGNORECASE
)


def _check_error_text_intact(t) -> list[Item]:
    """tests.bsl не должен обрезать ОписаниеОшибки(): вместе с хвостом теряется маркер оси P."""
    text = (t.dir / "tests.bsl").read_text(encoding="utf-8-sig")
    hits = [m.group(0) for m in _TRUNCATED_ERROR_RE.finditer(text)]
    if hits:
        return [
            (
                "fail",
                f"{t.id}: tests.bsl обрезает текст исключения ({hits[0]}…) — "
                f"платформенный маркер теряется, балл P завышается",
            )
        ]
    return []


# ── 3. когерентность эталонов (эталон проходит свои тесты) ────────────────────


def _check_canonicals(only: set[str] | None = None, category: str | None = None) -> Section:
    proto = load_protocol_l1()
    tasks = [t for t in load_tasks() if t.canonical and t.testable]
    if only:
        tasks = [t for t in tasks if t.id in only]
    if category:
        tasks = [t for t in tasks if t.category == category]
    tasks_a = [t for t in tasks if t.category == "A"]
    tasks_b = [t for t in tasks if t.category == "B"]
    runner = get_runner()

    items: list[Item] = []
    work = Path(tempfile.mkdtemp(prefix="prism_check_"))
    # Эталоны независимы (свой work/<id>, контейнер B изолирован) → считаем параллельно,
    # как в score. Кап ≤4: B — это 1С-контейнеры, упираемся в RAM. На вердикт не влияет.
    workers = min(4, os.cpu_count() or 1)

    # — категория A: OneScript
    if not runner.available():
        items.append(("skip", f"кат. A: пропуск (M — гейт): {runner.unavailable_reason()}"))
        tasks_a = []
    diags = _canonical_diagnostics(tasks_a, work)  # S/O — батч BSL LS, {id: [диагностики]} или None

    def _check_a(t) -> Item:
        code = t.canonical.read_text(encoding="utf-8")
        # M — ЖЁСТКИЙ гейт: эталон обязан пройти свои тесты на 100%
        m = score_m(code, t.tests, proto, work / f"{t.id}_cm", name=f"cm_{t.id}", runner=runner)
        m_ok = m.executed and m.passed == m.total and m.score == 10
        # S — статикой, для показа (эталон ожидаем чистым по синтаксису)
        s_txt = "S:LS n/a" if diags is None else f"S={score_s(diags.get(t.id, []), proto, code)[0]}"

        # Ось O — ДВА ЯКОРЯ. Эталон должен мериться оптимальным (O≥8), а нарочно медленный,
        # но КОРРЕКТНЫЙ baseline — низким (≤4). Так задача машинно доказывает, что метрика
        # видит её сложность (нет слепой зоны cost_model: тормоз baseline сидит в
        # инструментированной встроенной или в явном цикле, а не в невидимой команде).
        # Только для A-задач с perf.yaml.
        if t.perf is None:
            return (
                "ok" if m_ok else "fail",
                f"{t.id}: эталон M={m.score} ({m.passed}/{m.total}) · {s_txt} · O: без perf.yaml",
            )
        if t.perf_baseline is None:
            return (
                "fail",
                f"{t.id}: есть perf.yaml, но нет perf_baseline.bsl — ось O не доказана "
                "(нужен корректный, но медленный якорь; см. CONTRIBUTING)",
            )

        pats = t.tests.entry_point_patterns if t.tests else []
        oc = score_o_exec(
            code, t.perf, pats, proto, work / f"{t.id}_oc", name=f"oc_{t.id}", runner=runner
        )
        bcode = t.perf_baseline.read_text(encoding="utf-8")
        bm = score_m(bcode, t.tests, proto, work / f"{t.id}_bm", name=f"bm_{t.id}", runner=runner)
        ob = score_o_exec(
            bcode,
            t.perf,
            pats,
            proto,
            work / f"{t.id}_ob",
            name=f"ob_{t.id}",
            runner=runner,
            timeout=ANCHOR_O_TIMEOUT_S,
        )

        canon_ok = m_ok and oc.score is not None and oc.score >= 8
        base_ok = bm.executed and bm.passed == bm.total and bm.score == 10
        base_slow = ob.score is not None and ob.score <= 4
        gate = canon_ok and base_ok and base_slow

        txt = f"{t.id}: эталон M={m.score} O={oc.score} · baseline M={bm.score} O={ob.score} · {s_txt}"
        if gate:
            reason = ""
        elif not m_ok:
            reason = f" — эталон не проходит тесты (M={m.score})"
        elif oc.score is None or oc.score < 8:
            reason = f" — эталон не мерится оптимальным (O={oc.score}): проверьте canonical/p_opt"
        elif not base_ok:
            reason = f" — baseline некорректен (M={bm.score}): якорь обязан быть верным решением"
        elif ob.score is None:
            reason = f" — baseline не измерен ({ob.note})"
        else:
            reason = " — baseline не пойман (O>4): СЛЕПАЯ ЗОНА — сложность в неинструментированной встроенной или perf-вход не худший"
        return ("ok" if gate else "fail", txt + reason)

    if tasks_a:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            items.extend(pool.map(_check_a, tasks_a))  # map сохраняет порядок задач

    # — категория B: исполнение против синтетической базы (тот же жёсткий гейт)
    if tasks_b and not onec.available():
        items.append(("skip", f"кат. B: пропуск (M/P — гейт): {onec.unavailable_reason()}"))
        tasks_b = []

    def _run_b(t, code: str, tag: str):
        """Корректность решения кат. B против синтетической базы: (прошёл ли гейт, run)."""
        run = onec.run_candidate(code, t.dir, work / f"{t.id}_{tag}", t.entry_point_patterns)
        ok = (
            run.status == "ok"
            and run.total > 0
            and run.passed == run.total
            and not run.platform_errors
            and not run.compile_error_lines
        )
        return ok, run

    def _check_b(t) -> Item:
        code = t.canonical.read_text(encoding="utf-8-sig")
        m_ok, run = _run_b(t, code, "cm")
        m_txt = (
            f"S=10 · M=10 ({run.passed}/{run.total}) · P чисто"
            if m_ok
            else f"{run.status}: {run.passed}/{run.total}"
            f"{' · компиляция: ' + str(run.compile_errors[:1]) if run.compile_error_lines else ''}"
            f"{' · платформенные ошибки: ' + str(run.platform_errors) if run.platform_errors else ''}"
            f"{' · ' + (run.log or run.infra_detail)[:120] if not m_ok else ''}"
        )

        # Ось O — ДВА ЯКОРЯ, как в категории A. Эталон обязан мериться оптимальным (O≥8), а
        # нарочно дорогой, но КОРРЕКТНЫЙ baseline — низким (≤4). Так задача машинно доказывает,
        # что её нагрузочный профиль ловит порок: и что perf.grow растит то, что надо, и что
        # выбранный perf.count видит именно эту разницу (для строчных метрик это критично —
        # при росте базы внутрь ответа растёт и правильное решение, см. b_exec_scoring).
        if t.perf is None:
            return ("ok" if m_ok else "fail", f"{t.id}: эталон (1С) {m_txt} · O: без perf.yaml")
        if t.perf_baseline is None:
            return (
                "fail",
                f"{t.id}: есть perf.yaml, но нет perf_baseline.bsl — ось O не доказана "
                "(нужен корректный, но дорогой якорь; см. CONTRIBUTING)",
            )

        oc = score_o_b_exec(code, t.dir, t.perf, proto, work / f"{t.id}_oc", t.entry_point_patterns)
        bcode = t.perf_baseline.read_text(encoding="utf-8-sig")
        base_ok, brun = _run_b(t, bcode, "bm")
        ob = score_o_b_exec(
            bcode, t.dir, t.perf, proto, work / f"{t.id}_ob", t.entry_point_patterns
        )

        # Порог «якорь пойман» — из протокола: у шкалы строк он свой, потому что её нижний
        # балл выше (рост объёма дешевле роста числа обращений, см. b_rows_scoring).
        anchor_max = proto.o_b_scoring_for(t.perf.count).anchor_max or 4

        canon_ok = m_ok and oc.score is not None and oc.score >= 8
        base_slow = ob.score is not None and ob.score <= anchor_max
        gate = canon_ok and base_ok and base_slow

        txt = (
            f"{t.id}: эталон (1С) {m_txt} · O={oc.score} ({oc.metric} {oc.counts}) · "
            f"якорь M={brun.passed}/{brun.total} O={ob.score} ({ob.counts})"
        )
        if gate:
            reason = ""
        elif not m_ok:
            reason = " — эталон не проходит тесты"
        elif oc.score is None or oc.score < 8:
            reason = (
                f" — эталон не мерится оптимальным (O={oc.score}"
                f"{', ' + oc.note if oc.note else ''}): проверьте canonical/p_opt/count"
            )
        elif not base_ok:
            reason = " — якорь некорректен: он обязан быть ВЕРНЫМ решением, просто дорогим"
        elif ob.score is None:
            reason = f" — якорь не измерен ({ob.note})"
        else:
            reason = (
                f" — якорь не пойман (O={ob.score}>{anchor_max}): СЛЕПАЯ ЗОНА — либо perf.grow "
                f"растит базу внутрь ответа, либо счётчик {ob.metric} этот порок не видит"
            )
        return ("ok" if gate else "fail", txt + reason)

    if tasks_b:
        with (
            progress_bar("эталоны кат. B (1С)", len(tasks_b)) as advance,
            ThreadPoolExecutor(max_workers=workers) as pool,
        ):
            for it in pool.map(_check_b, tasks_b):  # порядок задач сохранён
                items.append(it)
                advance()

    if not items:
        items.append(("warn", "нет задач с эталоном и тестами для проверки"))
    return {"title": "Когерентность эталонов", "items": items}


def _canonical_diagnostics(tasks, work: Path) -> dict | None:
    """Один батч BSL LS по всем эталонам → {id: диагностики}. None — анализатор недоступен."""
    if not bsl_ls.available():
        return None
    src = work / "_bslls" / "src"
    src.mkdir(parents=True, exist_ok=True)
    for t in tasks:
        (src / f"{t.id}.bsl").write_text(t.canonical.read_text(encoding="utf-8"), encoding="utf-8")
    report = bsl_ls.analyze(src, work / "_bslls" / "out")
    return {t.id: report.get(f"{t.id}.bsl", []) for t in tasks}


# ── 4. доступность инструментов по осям ──────────────────────────────────────


def _check_instruments() -> Section:
    items: list[Item] = []
    runner = get_runner()
    if runner.available():
        items.append(("ok", f"M (meaning): раннер {runner.name}"))
    else:
        items.append(("warn", f"M (meaning): {runner.unavailable_reason()} — ось не измеряется"))
    if bsl_ls.available():
        items.append(("ok", f"S/O (syntax/optimization): {bsl_ls.describe()}"))
    else:
        items.append(("warn", f"S/O: {bsl_ls.unavailable_reason()} — оси не измеряются"))
    if onec.available():
        # Форк-патч: в нативном режиме DOCKER_IMAGE — метка платформы (native-win:<версия>),
        # называть её «docker-образ» в отчёте было бы неверно.
        label = (
            f"исполнитель {onec.DOCKER_IMAGE}"
            if getattr(onec, "IS_WINDOWS_NATIVE", False)
            else f"docker-образ {onec.DOCKER_IMAGE}"
        )
        items.append(("ok", f"S/M/P кат. B (1С): {label}"))
    else:
        items.append(("warn", f"M/P кат. B: {onec.unavailable_reason()}"))
    return {"title": "Инструменты по осям", "items": items}
