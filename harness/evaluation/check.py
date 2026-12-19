"""Проверка целостности бенчмарка (prism check): контракты + задания + эталоны.

Три уровня, от дешёвого к дорогому:
 1. Контракты метрики — конституция/протокол/издания/генерация грузятся и
    согласованы между собой (оси, шкала, банды, веса, белый список скореров).
 2. Контракты заданий и связи между файлами пакета. Режим --static завершается здесь.
 3. Когерентность эталонов — самый сильный инвариант: canonical.bsl каждой задачи
    ПРОХОДИТ свои же скрытые тесты на 100%. Разом валидирует и тесты, и эталон.
    Для A нужен OneScript, для B — 1С. При отсутствии инструмента срез пропускается.

Плюс срез доступности инструментов по осям (oscript / BSL LS+java).

run_checks() возвращает (секции, ok). ok=False, если есть хоть один FAIL
(нарушенный контракт или эталон, не прошедший свои тесты). Печать — в cli.py.
"""

from __future__ import annotations

import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path

from harness import PRISM
from harness.bank import releases
from harness.bank.conditions import load_conditions
from harness.bank.tags import load_tags_vocab
from harness.bank.tasks import load_tasks
from harness.bank.validation import load_controls, validate_platform_package
from harness.execute import bsl_ls
from harness.execute.environment import activate, current, in_worker
from harness.execute.onec import runner as onec
from harness.execute.runner import get_runner
from harness.generate.adapters.registry import REASONING_EFFORTS
from harness.generate.config import load_edition, load_generation
from harness.generate.usage.pricing import load_pricing
from harness.report import catalog
from harness.score.meaning import score_m, score_m_onec
from harness.score.metrics import Constitution, ProtocolL1, evaluation_for
from harness.score.optimization_b_exec import score_o_b_exec
from harness.score.optimization_exec import score_o_exec
from harness.score.platform import score_p_onec
from harness.score.quality import SCORER_TO_AXIS
from harness.score.syntax import score_s, score_s_onec
from harness.settings import execution_settings, worker_limit
from harness.utils.diagnostics import log

# Якорная проверка оси O (кат. A): baseline мерится лишь на «медленный», точное число не нужно —
# короткий лимит на размер, иначе патологический O(n²)-якорь ждёт полные 60с на большом входе.
ANCHOR_O_TIMEOUT_S = 30

# Статусы пунктов: ok — норма; warn — деградация (не ошибка); fail — нарушение; skip — не проверяли
Item = tuple[str, str]  # (status, text)
Section = dict  # {"title": str, "items": list[Item]}


def run_checks(
    only: set[str] | None = None,
    category: str | None = None,
    release: str | None = None,
    *,
    static: bool = False,
    controls: bool = False,
    concurrency: int | None = None,
    progress=None,
) -> tuple[list[Section], bool]:
    """Сначала контракты и пакеты. К исполнению переходим только после успешной проверки."""
    workers = worker_limit(execution_settings(), "validation", concurrency)[0]
    log.debug("check_controls" if controls else "check_packages", extra={"check_workers": workers})
    if static and controls:
        raise ValueError("Нельзя запускать контроли при статической проверке")
    try:
        selected = release or releases.defaults().default_release
        const, proto = evaluation_for(selected)
        conditions = load_conditions(selected)
    except (ValueError, OSError, KeyError) as exc:
        return [{"title": "Контракты метрики", "items": [("fail", str(exc))]}], False
    sections = [_check_contracts(const, proto)]
    try:
        tasks = load_tasks(release=release)
    except Exception as exc:  # noqa: BLE001 — ошибка входных данных должна попасть в отчёт
        sections.append(
            {"title": "Контракты заданий", "items": [("fail", f"загрузка задач: {exc}")]}
        )
        return sections, False
    chosen = [
        t for t in tasks if (not category or t.category == category) and (not only or t.id in only)
    ]
    section = _check_tasks(release, tasks=chosen)
    sections.append(section)
    missing = (only or set()) - {t.id for t in chosen}
    if missing:
        section["items"].append(("fail", f"Нет задач в выборке: {', '.join(sorted(missing))}"))
    elif not chosen:
        section["items"].append(("fail", "В выборке нет задач"))
    if any(st == "fail" for s in sections for st, _ in s["items"]):
        return sections, False
    if not static:
        environment = conditions.environment
        categories = {t.category for t in chosen}
        try:
            facts = None
            if "B" in categories:
                with activate(environment):
                    if environment.platform.build or onec.available():
                        facts = onec.verify_platform(environment)
                        section["items"].append(("ok", f"{environment.id}: 1С {facts['build']}"))
            with activate(environment, facts["image_id"] if facts else None):
                if controls:
                    sections.append(_check_controls(chosen, workers))
                else:
                    sections.extend(
                        [
                            _check_canonicals(chosen, proto, progress, workers),
                            _check_instruments(categories),
                        ]
                    )
        except ValueError as exc:
            section["items"].append(("fail", str(exc)))
            return sections, False
    ok = not any(st == "fail" for s in sections for st, _ in s["items"])
    return sections, ok


def _lock_label(value: bool | None) -> str:
    return {True: "да", False: "нет", None: "нет данных"}[value]


def _check_controls(tasks, workers=None) -> Section:
    items: list[Item] = []
    section = {"title": "Контрольные решения", "items": items}
    plans = []
    for task in tasks:
        plan = load_controls(task) if task.category == "B" else None
        if plan is None:
            items.append(("skip", f"{task.id}: нет controls/manifest.yaml"))
        else:
            plans.append((task, plan))
    if not plans:
        items.append(("fail", "В выборке нет объявленных контрольных решений"))
        return section
    if not onec.available():
        items.append(("fail", onec.unavailable_reason()))
        return section
    with tempfile.TemporaryDirectory(prefix="prism_controls_", ignore_cleanup_errors=True) as work:

        def evaluate(job):
            task, plan, name, expected = job
            source = task.dir / "controls" / name
            run = onec.run_candidate(
                source.read_text(encoding="utf-8-sig"),
                task.dir,
                Path(work) / task.id / source.stem,
                task.entry_point_patterns,
            )
            faults = plan.platform_error_tests.get(name, 0)
            valid = (
                run.status == "ok"
                and not run.compile_error_lines
                and (faults > 0 or not run.platform_errors)
                and run.platform_error_tests == faults
                and (run.passed, run.total) == (expected, plan.total)
            )
            text = (
                f"{task.id} · {name} · {run.passed}/{run.total}, ожидалось {expected}/{plan.total}"
            )
            if name in plan.lock_before_read:
                expected_lock = plan.lock_before_read[name]
                valid = valid and run.lock_before_read is expected_lock
                text += (
                    f" · блокировка до чтения: {_lock_label(run.lock_before_read)},"
                    f" ожидалось {_lock_label(expected_lock)}"
                )
            if faults or run.platform_error_tests:
                text += f" · ошибок платформы {run.platform_error_tests}, ожидалось {faults}"
            if not valid:
                text += f" · {run.status} · {(run.infra_detail or run.log or str(run.platform_errors))[:160]}"
            return ("ok" if valid else "fail", text)

        jobs = (
            (task, plan, name, expected)
            for task, plan in plans
            for name, expected in plan.passed.items()
        )
        workers = workers or worker_limit(execution_settings(), "validation")[0]
        with ThreadPoolExecutor(max_workers=workers) as pool:
            items.extend(pool.map(in_worker(evaluate), jobs))
    return section


# ── 1. контракты метрики ─────────────────────────────────────────────────────


def _check_contracts(const: Constitution, proto: ProtocolL1) -> Section:
    items: list[Item] = []
    try:
        gen = load_generation()
    except Exception as e:  # noqa: BLE001 — показываем как fail
        return {"title": "Контракты метрики", "items": [("fail", f"загрузка: {e}")]}

    items.append(
        ("ok", f"конституция v{const.version}: оси {list(const.axes)}, шкала {const.valid_scores}")
    )

    items.append(("ok", f"протокол L1 v{proto.version}: оси и шкалы согласованы с конституцией"))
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


def _check_tasks(release: str | None = None, *, tasks=None) -> Section:
    items: list[Item] = []
    try:
        if tasks is None:
            tasks = load_tasks(release=release)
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

    # Общий каталог проверяем один раз при вызове без явного выпуска.
    if release is None:
        if catalog.is_current():
            items.append(("ok", "банк задач (tasks/README.md) актуален"))
        else:
            items.append(
                (
                    "fail",
                    "банк задач (tasks/README.md) устарел — пересоберите: prism docs --catalog",
                )
            )
    return {"title": "Контракты заданий", "items": items}


def _check_task_b(t) -> list[Item]:
    errors = validate_platform_package(t)
    if errors:
        return [("fail", f"{t.id}: {error}") for error in errors]
    return [("ok", f"{t.id}: файлы пакета и связи проверены")]


# ── 3. когерентность эталонов (эталон проходит свои тесты) ────────────────────


def _check_canonicals(selected, proto: ProtocolL1, progress=None, workers=None) -> Section:
    with tempfile.TemporaryDirectory(prefix="prism_check_", ignore_cleanup_errors=True) as work:
        return _run_canonicals(selected, proto, Path(work), progress, workers)


def _anchor_limit(proto: ProtocolL1, count: str) -> int:
    """У старой шкалы без явного порога предел 4. Ноль — допустимый порог."""
    limit = proto.o_b_scoring_for(count).anchor_max
    return 4 if limit is None else limit


def _run_canonicals(
    selected, proto: ProtocolL1, work: Path, progress=None, workers=None
) -> Section:
    tasks = [t for t in selected if t.canonical and t.testable]
    tasks_a = [t for t in tasks if t.category == "A"]
    tasks_b = [t for t in tasks if t.category == "B"]
    items: list[Item] = []
    workers = workers or worker_limit(execution_settings(), "validation")[0]
    runner = get_runner() if tasks_a else None
    if runner is not None and not runner.available():
        items.append(("skip", f"кат. A: пропуск (M — гейт): {runner.unavailable_reason()}"))
        tasks_a = []
    diags = _canonical_diagnostics(tasks_a, work) if tasks_a else None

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
                f"{t.id}: отсутствует дорогое решение для основного профиля — ось O не доказана "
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
            items.extend(pool.map(in_worker(_check_a), tasks_a))  # map сохраняет порядок задач

    # — категория B: исполнение против синтетической базы (тот же жёсткий гейт)
    if tasks_b and not onec.available():
        items.append(("skip", f"кат. B: пропуск (M/P — гейт): {onec.unavailable_reason()}"))
        tasks_b = []

    def _run_b(t, code: str, tag: str):
        """Корректность решения кат. B против синтетической базы: (прошёл ли гейт, run)."""
        run = onec.run_candidate(code, t.dir, work / f"{t.id}_{tag}", t.entry_point_patterns)
        score, detail = score_m_onec(run, proto, lock_required=t.lock_order_check)
        ok = (
            score == 10
            and run.total > 0
            and detail["meaning_passed"] == detail["meaning_total"]
            and not run.platform_errors
            and not run.compile_error_lines
        )
        counts = (
            f"{detail.get('meaning_passed', run.passed)}/{detail.get('meaning_total', run.total)}"
        )
        if t.lock_order_check:
            counts += f" · блокировка до чтения: {_lock_label(run.lock_before_read)}"
        return ok, run, counts

    def _check_b(t) -> Item:
        code = t.canonical.read_text(encoding="utf-8-sig")
        m_ok, run, counts = _run_b(t, code, "cm")
        syntax, _ = score_s_onec(run, proto)
        platform, _ = score_p_onec(run, proto)
        m_txt = (
            f"S={syntax} · M=10 ({counts}) · P={platform if platform is not None else 'нет замера'}"
            if m_ok
            else f"{run.status}: {counts}"
            f"{' · компиляция: ' + str(run.compile_errors[:1]) if run.compile_error_lines else ''}"
            f"{' · платформенные ошибки: ' + str(run.platform_errors) if run.platform_errors else ''}"
            f"{' · ' + (run.log or run.infra_detail)[:120] if not m_ok else ''}"
        )

        status = "ok" if m_ok else "fail"
        lines = [f"{t.id}: эталон (1С) {m_txt}"]
        alternative = t.dir / "alternative.bsl"
        if alternative.is_file():
            valid, _, alt_counts = _run_b(t, alternative.read_text(encoding="utf-8-sig"), "alt")
            lines.append(f"альтернатива M={alt_counts}")
            if not valid:
                status = "fail"
                lines.append("альтернативное решение не прошло проверку")

        if t.perf is None:
            return status, " · ".join([*lines, "O: без нагрузочного профиля"])
        if t.perf_baseline is None:
            return "fail", f"{t.id}: отсутствует дорогое решение для основного профиля"

        # У каждого профиля свой счётчик и свой корректный, но дорогой контроль.
        profiles = {"main": (t.perf, t.perf_baseline), **t.additional_profiles()}
        for name, (spec, baseline) in profiles.items():
            slow = baseline.read_text(encoding="utf-8-sig")
            tag = "bm" if name == "main" else f"{name}_m"
            valid, _, slow_counts = _run_b(t, slow, tag)
            fast_o = score_o_b_exec(
                code, t.dir, spec, proto, work / f"{t.id}_{name}_oc", t.entry_point_patterns
            )
            slow_o = score_o_b_exec(
                slow, t.dir, spec, proto, work / f"{t.id}_{name}_ob", t.entry_point_patterns
            )
            lines.append(
                f"{name} {spec.count} O={fast_o.score} {fast_o.counts}"
                f" / якорь M={slow_counts} O={slow_o.score} {slow_o.counts}"
            )
            limit = _anchor_limit(proto, spec.count)
            problems = []
            if fast_o.score is None or fast_o.score < 8:
                problems.append(f"эталон O={fast_o.score}, требуется ≥8 {fast_o.note}".strip())
            if not valid:
                problems.append("дорогое решение не прошло функциональную проверку")
            if slow_o.score is None or slow_o.score > limit:
                problems.append(f"якорь O={slow_o.score}, требуется ≤{limit} {slow_o.note}".strip())
            if problems:
                status = "fail"
                lines.extend(problems)
        return status, " · ".join(lines)

    if tasks_b:
        with (
            (
                progress("эталоны кат. B (1С)", len(tasks_b))
                if progress
                else nullcontext(lambda: None)
            ) as advance,
            ThreadPoolExecutor(max_workers=workers) as pool,
        ):
            for it in pool.map(in_worker(_check_b), tasks_b):  # порядок задач сохранён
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


def _check_instruments(categories: set[str] | None = None) -> Section:
    """Общий preflight проверяет всё, prism check — инструменты выбранных категорий."""
    items: list[Item] = []
    if categories is None or "A" in categories:
        runner = get_runner()
        if runner.available():
            items.append(("ok", f"M/O кат. A: раннер {runner.name}"))
        else:
            items.append(("warn", f"M/O кат. A: {runner.unavailable_reason()}"))
        if bsl_ls.available():
            items.append(("ok", f"S кат. A: {bsl_ls.describe()}"))
        else:
            items.append(("warn", f"S кат. A: {bsl_ls.unavailable_reason()}"))
    if categories is None or "B" in categories:
        if (
            current()
            and "B" in current().profile.diagnostics
            and not (categories is None or "A" in categories)
        ):
            if bsl_ls.available():
                items.append(("ok", f"Диагностика кат. B: {bsl_ls.describe()}"))
            else:
                items.append(("warn", f"Диагностика кат. B: {bsl_ls.unavailable_reason()}"))
        if onec.available():
            items.append(("ok", f"1С кат. B: docker-образ {onec.image_name()}"))
        else:
            items.append(("warn", f"1С кат. B: {onec.unavailable_reason()}"))
    return {"title": "Инструменты по осям", "items": items}
