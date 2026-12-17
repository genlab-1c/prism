"""Оценка готовых решений. Движок вызывает скореры и возвращает запись L1.

Сохранение и дозапись выполняет evaluation.store. Вывод таблиц и подписка
на события относятся к CLI. Отсутствие наблюдателя не меняет оценку.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

from harness import PRISM
from harness.bank import holdout, releases
from harness.bank.conditions import load_conditions
from harness.bank.tasks import Task, load_tasks
from harness.evaluation.events import ScoreEvents
from harness.evaluation.protocol import scoring_snapshot
from harness.evaluation.results import latest_auto, latest_experiment, record_release
from harness.execute import bsl_ls
from harness.execute.environment import activate, in_worker
from harness.execute.onec import runner as onec
from harness.execute.runner import Runner, for_profile
from harness.experiments.revisions import check_manifest, digest
from harness.generate.config import load_edition
from harness.generate.hashing import compute_hash
from harness.score.meaning import fine_m, score_m, score_m_onec
from harness.score.metrics import Constitution, ProtocolL1, evaluation_for
from harness.score.optimization import blocked_by_meaning, score_o
from harness.score.optimization import o_correctness_gate as o_correctness_gate
from harness.score.optimization_b_exec import aggregate_b_profiles, score_o_b_exec
from harness.score.optimization_exec import score_o_exec
from harness.score.platform import score_p_onec
from harness.score.quality import SCORER_TO_AXIS, compute_q, coverage
from harness.score.registry import resolve_scorer
from harness.score.syntax import score_s, score_s_onec
from harness.settings import evaluation_workers
from harness.utils import diagnostics as diag
from harness.utils.bsl import extract_code as extract_code
from harness.utils.runtime import runtime_snapshot


def _task_coverage(scores: dict, task: Task, constitution: Constitution) -> dict[str, int]:
    """Применимость задаёт пакет задачи, независимо от результата и выбранных скореров."""
    measured, applicable = coverage(
        scores, task.category, constitution, optimization_applicable=task.optimization_applicable
    )
    return {"measured": measured, "applicable": applicable}


def _failed_generation_run(r: dict, task: Task, constitution: Constitution) -> dict | None:
    """Прогон с провалившейся генерацией (success=False) → N/A по всем осям, а НЕ 0.

    Сетевой/доступовый сбой (например 404 «unknown model») не должен топить балл модели,
    будто она «выдала плохой код»: это «не измерено». Прогоны без поля success (легаси)
    считаем валидными → возврат None (оцениваем как обычно).
    """
    if r.get("success") is False:
        axes = constitution.axes
        reason = (r.get("error") or "генерация не удалась")[:200]
        scores: dict = {a: None for a in axes}
        scores["Q"] = None
        detail: dict = {
            a: {"unmeasured": "generation_failed", "reason": f"генерация не удалась: {reason}"}
            for a in axes
        }
        if not task.optimization_applicable:
            detail["O"] = {"unmeasured": "no_execution_profile"}
        detail["coverage"] = _task_coverage(scores, task, constitution)
        return {"scores": scores, "bands": {"M": None, "P": None}, "detail": detail}
    return None


@dataclass
class Instruments:
    """Контекст инструментов для скореров одного кандидата.

    runner — раннер OneScript (ось M кат. A). diagnostics — диагностики BSL LS
    этого кандидата для осей S/O (None = анализатор недоступен → ось «не
    измерена»; [] = файл чист). onec_run — кэш результата исполнения в 1С для
    категории B: ОДИН прогон, из него и M (passed/total), и P (платформенные
    ошибки). Каждый скорер берёт из контекста только нужное ему.
    """

    runner: Runner | None = None
    diagnostics: list[dict] | None = None
    onec_run: onec.OneCRunResult | None = None
    stage: Callable[[str], None] | None = None
    axis_done: Callable | None = None
    _onec_available: bool | None = None

    def has_onec(self) -> bool:
        """Все оси одной попытки используют один ответ Docker о доступности образа."""
        if self._onec_available is None:
            self._onec_available = self.onec_run is not None or onec.available()
        return self._onec_available


def _onec_run_for(
    task: Task, code: str, work_dir: Path, instr: Instruments
) -> onec.OneCRunResult | None:
    """Исполнение кандидата B против синтетической базы — один раз на кандидата."""
    if instr.onec_run is None and instr.has_onec():
        instr.onec_run = onec.run_candidate(
            code, task.dir, work_dir / "onec", task.entry_point_patterns
        )
    return instr.onec_run


# ── реестр скореров: ось → как её посчитать ──────────────────────────────────
#
# Контракт: (task, code, protocol, work_dir, instr) → (score|None, detail).
# None = ось не измерена (нет инструмента/тестов). Сюда подключаются O/P.
# Для M и P score — ПЛАВНЫЙ (доля × 10, лидербордный); ступенька (дискретная ступень
# шкалы 0..10) для сверки с экспертом кладётся в detail["band"] и поднимается в
# run["bands"] (см. score_candidate).


def _score_meaning(
    task: Task, code: str, protocol: ProtocolL1, work_dir: Path, instr: Instruments
) -> tuple[float | None, dict]:
    if not task.testable:
        return None, {
            "unmeasured": "missing_tests",
            "reason": "нет скрытых тестов — ось M не исполнима",
        }
    if task.category == "B":  # исполнение в 1С (синтетическая база)
        run = _onec_run_for(task, code, work_dir, instr)
        if run is None:
            return None, {"unmeasured": "tool_unavailable", "reason": onec.unavailable_reason()}
        return score_m_onec(run, protocol, lock_required=task.lock_order_check)
    res = score_m(code, task.tests, protocol, work_dir, name="cand", runner=instr.runner)
    if res.score is None:  # ось не измерена (нет раннера)
        return None, res.model_dump(exclude={"score"})
    return (
        fine_m(res.passed, res.total, res.executed),
        {**res.model_dump(exclude={"score", "unmeasured"}), "band": res.score},
    )


def _score_syntax(
    task: Task, code: str, protocol: ProtocolL1, work_dir: Path, instr: Instruments
) -> tuple[int | None, dict]:
    if task.category == "B":  # S(B) — компилятор 1С (/CheckModules)
        run = _onec_run_for(task, code, work_dir, instr)
        if run is None:
            return None, {"unmeasured": "tool_unavailable", "reason": onec.unavailable_reason()}
        return score_s_onec(run, protocol)
    if instr.diagnostics is None:
        return None, {
            "unmeasured": "tool_unavailable",
            "reason": f"BSL LS недоступен — {bsl_ls.unavailable_reason()}",
        }
    # Вердикт «собирается ли» — у движка, который этот же код ИСПОЛНЯЕТ на оси M. BSL LS
    # остаётся мерой тяжести: он парсер, а не компилятор (см. compile_check в протоколе).
    return score_s(
        instr.diagnostics, protocol, code, compile_output=_engine_check(code, work_dir, instr)
    )


def _engine_check(code: str, work_dir: Path, instr: Instruments) -> str | None:
    """Вывод `oscript -check` по модулю кандидата. None — раннер недоступен, вердикта нет."""
    if instr.runner is None or not instr.runner.available():
        return None
    work_dir.mkdir(parents=True, exist_ok=True)
    script = work_dir / "cand.check.os"
    script.write_text(code, encoding="utf-8")
    res = instr.runner.check_os(script)
    if res.timed_out:  # таймаут разбора — вердикта нет, тяжесть считает парсер
        return None
    return f"{res.stdout}\n{res.stderr}".strip()


def _score_optimization(
    task: Task, code: str, protocol: ProtocolL1, work_dir: Path, instr: Instruments
) -> tuple[int | None, dict]:
    if task.category == "B" and protocol.axes["O"].execution_only and task.perf is None:
        return None, {
            "unmeasured": "missing_profile"
            if task.optimization_applicable
            else "no_execution_profile",
            "leg": "O-исп-B",
            "reason": "Нет обязательного профиля"
            if task.optimization_applicable
            else "O неприменима по условию задачи",
        }
    if not task.optimization_applicable:
        diagnostic = {}
        if instr.diagnostics is not None:
            value, diagnostics = score_o(instr.diagnostics, protocol)
            diagnostic = {"static_score": value, **diagnostics}
        return None, {
            "unmeasured": "no_execution_profile",
            "leg": "static_only",
            "reason": "Нет исполнительного профиля",
            "diagnostic": diagnostic,
        }

    # Есть perf.yaml → O мерится ИСПОЛНЕНИЕМ (O-исп). Статический O-авто как откат НЕ берём:
    # в алгоритмике A он бесполезен (потолок 10), для B — исполнение честнее и полнее.
    if task.perf is not None:
        if task.category == "B":
            # O-исп категории B: оптимальность обращений к СУБД (техжурнал), растущая база.
            if not instr.has_onec():
                return None, {
                    "unmeasured": "tool_unavailable",
                    "reason": f"O-исп(B): {onec.unavailable_reason()}",
                    "leg": "O-исп-B",
                }

            def measure(name, spec, directory):
                def progress(index: int, total: int, size: int) -> None:
                    if instr.stage:
                        instr.stage(f"O · {name} · замер {index}/{total} · N={size}")

                return score_o_b_exec(
                    code,
                    task.dir,
                    spec,
                    protocol,
                    directory,
                    task.entry_point_patterns,
                    on_measure=progress,
                )

            root = work_dir / "oexecb"
            results = {"main": measure("main", task.perf, root)}
            for name, (spec, _) in task.additional_profiles().items():
                results[name] = measure(name, spec, root / name)
            return aggregate_b_profiles(results)
        # Категория A: O-исп кодстатом (OneScript).
        if instr.runner is None or not instr.runner.available():
            return None, {
                "unmeasured": "tool_unavailable",
                "reason": "O-исп: раннер OneScript недоступен",
                "leg": "O-исп",
            }
        patterns = task.tests.entry_point_patterns if task.tests else []
        res = score_o_exec(
            code,
            task.perf,
            patterns,
            protocol,
            work_dir / "oexec",
            name="cand",
            runner=instr.runner,
        )
        # score=None (кандидат не исполнился / не нашли функцию) → N/A, не потолок O-авто
        return res.score, {**res.model_dump(exclude={"score"}), "leg": "O-исп"}
    # Задачи без perf (категория B): O-авто (статические perf/арх-антипаттерны BSL LS) —
    # но ТОЛЬКО для кода, который ИСПОЛНИЛСЯ. Гейт по исполнению: не скомпилировался /
    # не запустился → O = N/A. Не оцениваем оптимальность кода, который не видели работающим,
    # иначе статика льстит неисполнимому коду (ставила бы высокий балл мёртвому — см.
    # docs/measurement-gap.md). Прогон корректности кэширован (общий с осями M/P), без доп. докера.
    if task.category == "B":
        run = _onec_run_for(task, code, work_dir, instr) if task.testable else None
        if run is None:
            return None, {
                "unmeasured": "tool_unavailable",
                "reason": f"O-авто(B): прогон недоступен — {onec.unavailable_reason()}",
                "leg": "O-авто",
            }
        if run.status != "ok":
            return None, {
                "unmeasured": run.status,
                "reason": f"O-авто(B): код не исполнился (статус {run.status}) → N/A",
                "leg": "O-авто",
                "run_status": run.status,
            }
    if instr.diagnostics is None:
        return None, {
            "unmeasured": "tool_unavailable",
            "reason": f"BSL LS недоступен — {bsl_ls.unavailable_reason()}",
        }
    o, detail = score_o(instr.diagnostics, protocol)
    return o, {**detail, "leg": "O-авто"}


def _score_platform(
    task: Task, code: str, protocol: ProtocolL1, work_dir: Path, instr: Instruments
) -> tuple[float | None, dict]:
    """P из ТОГО ЖЕ прогона 1С, что и M (кэш instr.onec_run): один запуск, два сигнала.

    Возвращает ПЛАВНУЮ оценку (чистая доля × 10) для лидерборда; ступенька score_p
    (для сверки с экспертом) кладётся в detail["band"].
    """
    if not task.testable:
        return None, {
            "unmeasured": "missing_tests",
            "reason": "нет комплекта исполнения — ось P не исполнима",
        }
    run = _onec_run_for(task, code, work_dir, instr)
    if run is None:
        return None, {"unmeasured": "tool_unavailable", "reason": onec.unavailable_reason()}
    return score_p_onec(run, protocol)


SCORERS = {"S": _score_syntax, "M": _score_meaning, "O": _score_optimization, "P": _score_platform}

# Оси, чей инструмент — батч BSL LS (диагностики считаются один раз на прогон)
BSL_AXES = {"S", "O"}


# ── оценка одного кандидата ───────────────────────────────────────────────────


def score_candidate(
    task: Task,
    code: str,
    requested: set[str],
    constitution: Constitution,
    protocol: ProtocolL1,
    work_dir: Path,
    instr: Instruments,
) -> tuple[dict, dict]:
    """Диспетчеризация по исполнителю, закреплённому в L1 выбранного выпуска."""
    if (
        constitution.profile != protocol.profile
        or constitution.version not in protocol.compatible_constitutions
    ):
        raise ValueError("Несовместимые профиль SMOP, конституция и протокол L1")
    return resolve_scorer(protocol.scorer)(
        task, code, requested, constitution, protocol, work_dir, instr
    )


def score_atomic(
    task: Task,
    code: str,
    requested: set[str],
    constitution: Constitution,
    protocol: ProtocolL1,
    work_dir: Path,
    instr: Instruments,
) -> tuple[dict, dict]:
    """Все оси для одного кода → (scores {ось: балл|None, Q}, detail {ось: …}).

    scores[M], scores[P] — ПЛАВНЫЕ (доля × 10); scores[S], scores[O] — ступеньки.
    Q усредняет их как есть → лидерборд в полном разрешении. Ступеньки M/P для
    сверки с экспертом лежат в detail[ось]["band"] (поднимаются в run["bands"]).
    """
    applicable = set(constitution.applicable_axes(task.category))
    scores: dict[str, float | None] = {}
    detail: dict[str, dict] = {}
    # Порог O зависит от M даже при другой последовательности ключей в YAML.
    order = list(constitution.axes)
    if "O" in order and "M" in order and order.index("O") < order.index("M"):
        order.remove("O")
        order.insert(order.index("M") + 1, "O")
    for axis in order:
        if axis not in applicable or axis not in requested:
            scores[axis] = None
            if axis in applicable:
                detail[axis] = {"unmeasured": "not_requested"}
                if axis == "O" and not task.optimization_applicable:
                    detail[axis] = {"unmeasured": "no_execution_profile"}
            continue
        gate = blocked_by_meaning(scores.get("M"), protocol) if axis == "O" else None
        if gate is not None and task.perf is not None:
            # При M ниже порога результат нагрузки всё равно исключается из Q.
            scores["O"] = None
            detail["O"] = {
                "leg": "O-исп-B" if task.category == "B" else "O-исп",
                "gated_by_m": True,
                "unmeasured": "gated_by_m",
                "skipped": True,
                "note": f"Пропуск нагрузки при M < {gate:g}",
            }
            if instr.stage:
                instr.stage(f"O · пропуск при M < {gate:g}")
        elif axis not in SCORERS:
            scores[axis] = None
            detail[axis] = {"unmeasured": "missing_scorer", "reason": "скорер оси не реализован"}
        else:
            if instr.stage:
                stages = {"S": "Синтаксис", "M": "Тесты", "O": "Оптимизация", "P": "Платформа"}
                label = stages.get(axis, axis)
                if task.category == "B" and instr.onec_run is None and axis in "SMP":
                    label = "1С · база, компиляция и тесты"
                instr.stage(f"{axis} · {label}")
            scores[axis], detail[axis] = SCORERS[axis](task, code, protocol, work_dir, instr)
            # Статическая диагностика сохраняется, даже когда O исключена из Q.
            if gate is not None and scores[axis] is not None:
                scores[axis] = None
                detail[axis].update(
                    gated_by_m=True,
                    unmeasured="gated_by_m",
                    note=f"оптимальность не оцениваем — задача не решена (M<{gate:g})",
                )
        if instr.axis_done:
            instr.axis_done(axis, scores[axis], detail[axis])
    scores["Q"] = compute_q(
        scores, task.category, constitution, optimization_applicable=task.optimization_applicable
    )
    # Охват идёт рядом с Q всегда: Q считается по измеренным осям, поэтому без охвата
    # неполная запись выглядит наравне с полной, хотя за её баллом стоит меньше проверок.
    detail["coverage"] = _task_coverage(scores, task, constitution)
    return scores, detail


# ── прогон издания по эксперименту ────────────────────────────────────────────


def run(
    experiment_path: Path,
    edition_name: str,
    runner: Runner,
    model_names: set[str] | None = None,
    task_ids: set[str] | None = None,
    event_path: Path | None = None,
    progress_factory=None,
    concurrency: int | None = None,
) -> dict:
    workers = evaluation_workers(concurrency)
    if event_path and holdout.current() != "open":
        holdout.inside(holdout.storage(PRISM) / "results", event_path)
    if event_path and event_path.exists() and event_path.samefile(experiment_path):
        raise ValueError("Нельзя записывать журнал событий в исходный эксперимент")
    edition = load_edition(edition_name)
    experiment = json.loads(experiment_path.read_text(encoding="utf-8"))
    check_manifest(experiment_path, experiment)
    holdout.check_record(experiment)
    diag.bind(release=release_of(experiment))
    release = release_of(experiment) or releases.defaults().default_release
    constitution, protocol = evaluation_for(release)
    tasks = {t.id: t for t in load_tasks(release=release)}
    unknown = set(edition.scorers) - SCORER_TO_AXIS.keys()
    if unknown or not edition.scorers:
        raise ValueError(f"Некорректный набор скореров издания {edition_name}: {edition.scorers}")
    requested = {SCORER_TO_AXIS[s] for s in edition.scorers}

    audit = scoring_snapshot(experiment, tasks.values(), release, protocol)
    exp_id = experiment["experiment_name"]
    if Path(exp_id).name != exp_id or exp_id in {".", ".."}:
        raise ValueError("Недопустимое имя эксперимента")
    base = holdout.storage(PRISM)
    work_root = holdout.inside(base, base / "work" / exp_id)

    # Кандидаты в порядке эксперимента; уникальное имя файла → ключ диагностик BSL LS
    records = []
    seen = set()
    for tr in experiment["task_results"]:
        # Фильтр по ИМЕНИ, а не по id: id привязан к каналу доступа и у части моделей
        # менялся (OpenRouter ↔ AITUNNEL), поэтому в корпусе одна модель встречается под
        # двумя id. Имя стабильно — по нему же группируют воронка и статистика.
        if model_names is not None and tr["model_name"] not in model_names:
            continue  # частичный скоринг: считаем только указанные модели
        if task_ids is not None and tr["task_id"] not in task_ids:
            continue  # частичный скоринг: считаем только указанные задачи
        task = tasks.get(tr["task_id"])
        if task is None:
            raise ValueError(f"Задача {tr['task_id']} отсутствует в выпуске")
        model_safe = quote(tr["model_id"], safe="")
        if model_safe in {"", ".", ".."}:
            raise ValueError("Недопустимый идентификатор модели")
        for r in tr["runs"]:
            index = r["run_index"]
            if type(index) is not int or index < 0:
                raise ValueError("Некорректный номер попытки")
            key = tr["task_id"], tr["model_id"], index
            if key in seen:
                raise ValueError(f"Дубликат попытки {key}")
            seen.add(key)
            if r.get("outcome") == "solution" and not r.get("response_hash"):
                raise ValueError(f"Нет хеша ответа для {key}")
            if r.get("success") is not False and r.get("response_hash"):
                if compute_hash(r["response"]) != r["response_hash"]:
                    raise ValueError(f"Не совпадает хеш ответа для {key}")
            records.append(
                {
                    "tr": tr,
                    "r": r,
                    "task": task,
                    "code": "" if r.get("success") is False else extract_code(r["response"]),
                    "model_dir": model_safe,
                    "fname": f"{tr['task_id']}__{model_safe}__run{r['run_index']}.bsl",
                }
            )

    target = load_conditions(release).environment
    categories = {rec["task"].category for rec in records if rec["r"].get("success") is not False}
    environment = {"profile": target.id}
    if "A" in categories:
        version = target.tools.onescript.version
        runner = for_profile(runner, version)
        environment["onescript"] = {"version": version, "mode": runner.name}
    if "B" in categories:
        with activate(target):
            if target.platform.build or onec.available():
                environment.update(onec.verify_platform(target))
    diagnostics = [
        r
        for r in records
        if r["task"].category in target.diagnostics and r["r"].get("success") is not False
    ]
    # Фаза 1: один батч BSL LS на всех кандидатов (старт JVM дорог) → {имя: диагностики}
    observer = progress_factory(len(records), release, runner.name) if progress_factory else None
    progress = ScoreEvents(len(records), event_path, observer) if event_path or observer else None

    # Фаза 2: скоринг по осям. Кандидаты независимы → считаем параллельно (на баллы
    # не влияет: оценка из ответа модели, не из порядка/скорости). Результат собираем
    # в исходном порядке records, чтобы вывод оставался детерминированным.
    def _score_rec(rec: dict) -> dict:
        tr, r = rec["tr"], rec["r"]
        na = _failed_generation_run(r, rec["task"], constitution)
        if na is not None:  # генерация прогона не удалась → N/A, не 0
            return {
                "key": (tr["task_id"], tr["model_id"]),
                "tr": tr,
                "run": {"run_index": r["run_index"], "response_hash": r.get("response_hash"), **na},
            }
        diags = (
            None
            if diags_by_file is None or rec["task"].category not in target.diagnostics
            else diags_by_file.get(rec["fname"], [])
        )
        instr = Instruments(runner=runner, diagnostics=diags)
        if progress:
            instr.stage = lambda stage: progress.stage(rec["fname"], stage)
            instr.axis_done = lambda axis, score, detail: progress.axis_done(
                rec["fname"], axis, score, detail
            )
        # Два независимых пересчёта могут одновременно исполнять одну попытку.
        # Кеш измерений живёт отдельно от временных файлов раннеров.
        folder = work_root / tr["task_id"] / rec["model_dir"]
        folder.mkdir(parents=True, exist_ok=True)
        # При таймауте Docker может оставить файлы root без прав на очистку.
        with TemporaryDirectory(
            dir=folder, prefix=f"run{r['run_index']}-", ignore_cleanup_errors=True
        ) as work_dir:
            scores, detail = score_candidate(
                rec["task"], rec["code"], requested, constitution, protocol, Path(work_dir), instr
            )
        return {
            "key": (tr["task_id"], tr["model_id"]),
            "tr": tr,
            "run": {
                "run_index": r["run_index"],
                "response_hash": r.get("response_hash"),
                "scores": scores,  # M/P плавные — лидерборд
                "bands": {
                    a: detail.get(a, {}).get("band") for a in ("M", "P")
                },  # ступеньки для сверки с экспертом (L2)
                "detail": detail,
            },
        }

    runtime = runtime_snapshot()

    def evaluate(rec):
        with diag.scope(
            task_id=rec["tr"]["task_id"],
            model_id=rec["tr"]["model_id"],
            attempt=rec["r"]["run_index"] + 1,
        ):
            return evaluate_attempt(rec)

    def evaluate_attempt(rec):
        if progress:
            progress.start(rec)
        result = _score_rec(rec)
        result["run"]["runtime"] = runtime
        if outcome := rec["r"].get("outcome"):
            result["run"]["outcome"] = outcome
            result["run"]["trial_sha256"] = digest(rec["r"])
        for axis in "SMOP":
            if axis in result["run"]["scores"] and result["run"]["scores"][axis] is None:
                detail = result["run"].get("detail", {}).get(axis, {})
                reason = (
                    detail.get("unmeasured", "unmeasured")
                    if isinstance(detail, dict)
                    else "unmeasured"
                )
                if rec["r"].get("success") is False:
                    reason = "generation_failed"
                diag.log.debug("missing_axis", extra={"axis": axis, "reason": reason})
        if progress:
            progress.finish(rec["fname"], result["run"])
        return result

    with activate(target, environment.get("image_id")), progress if progress else nullcontext():
        diags_by_file = None
        if diagnostics and requested & BSL_AXES:
            if progress:
                progress.set_phase("Анализ BSL LS")
            diags_by_file = _batch_diagnostics(diagnostics, requested, work_root)
            if diags_by_file is not None:
                environment["bsl_ls"] = {
                    "version": target.tools.bsl_ls.version,
                    "mode": bsl_ls.get_analyzer().name,
                }
        if progress:
            progress.set_phase("Оценивание решений")
        if workers > 1 and len(records) > 1:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                scored = list(pool.map(in_worker(evaluate), records))
        else:
            scored = list(map(evaluate, records))
        if progress:
            progress.set_phase("Сборка отчёта")

    groups: dict[tuple, dict] = {}
    for res in scored:  # сборка в порядке records
        tr = res["tr"]
        group = groups.setdefault(
            res["key"],
            {
                "task_id": tr["task_id"],
                "model_id": tr["model_id"],
                "model_name": tr["model_name"],
                **({"route": tr["route"]} if tr.get("route") else {}),
                "runs": [],
            },
        )
        group["runs"].append(res["run"])

    return {
        "experiment_id": exp_id,
        "audit": audit,
        "release": release,
        "evaluator_id": "auto_l1",  # против expert_01 в экспертной разметке
        "edition": edition.name,
        "leaderboard_view": edition.leaderboard_view,  # как ранжировать сводку (см. print_summary)
        "runner": runner.name,
        **({"execution_environment": environment} if environment else {}),
        **(
            {"prompt_profile": experiment["prompt_profile"]}
            if experiment.get("prompt_profile")
            else {}
        ),
        "syntax_analyzer": f"bsl-ls {target.tools.bsl_ls.version}"
        if diags_by_file is not None
        else None,
        "smop_profile": protocol.profile,
        "scorer": protocol.scorer,
        "protocol_version": protocol.version,
        "constitution_version": constitution.version,
        "tasks": list(groups.values()),
    }


def _batch_diagnostics(
    records: list[dict], requested: set[str], work_root: Path
) -> dict[str, list[dict]] | None:
    """Один прогон BSL LS на всех кандидатов → {имя_файла: диагностики}.

    None — анализатор не нужен (издание не просит S/O) либо недоступен: оси S/O
    выйдут «не измерены». Иначе пишем плоскую src/ и анализируем разом.
    """
    records = [rec for rec in records if rec["r"].get("success") is not False]
    if not records or not (requested & BSL_AXES) or not bsl_ls.available():
        return None
    # При выборочном пересчёте анализируем только текущий набор решений.
    work_root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=work_root, prefix="_bslls-") as batch:
        src = Path(batch) / "src"
        src.mkdir()
        for rec in records:
            (src / rec["fname"]).write_text(rec["code"], encoding="utf-8")
        return bsl_ls.analyze(src, Path(batch) / "out")


def newest_experiment(category: str = "A", release: str | None = None) -> Path:
    """Последний эксперимент одной категории выбранного выпуска."""
    release = release or releases.defaults().default_release
    path = _latest_experiment(category, release)
    if path is None:
        raise SystemExit(f"Нет экспериментов категории {category} для выпуска {release}")
    return path


def _latest_experiment(category: str, release: str) -> Path | None:
    return latest_experiment(
        holdout.storage(PRISM) / "results",
        category,
        release,
        releases.defaults().legacy_release,
        split=holdout.current(),
    )


def newest_experiments(release: str | None = None) -> dict[str, Path]:
    """По одному эксперименту на категорию выбранного выпуска."""
    release = release or releases.defaults().default_release
    return {
        category: path
        for category in ("A", "B")
        if (path := _latest_experiment(category, release)) is not None
    }


def newest_auto(category: str | None = None, release: str | None = None) -> Path:
    """Последняя по времени НАСТОЯЩАЯ авто-оценка L1 из results/auto/ (mock игнорируется).

    category=None — across A/B (для `prism submit`); иначе только указанной категории."""
    release = release or releases.defaults().default_release
    path = _latest(category, release)
    if path is None:
        where = f" категории {category}" if category else ""
        raise SystemExit(f"в results/auto/ нет оценок L1{where} — сначала запустите prism score")
    return path


def _latest(category, release):
    return latest_auto(
        holdout.storage(PRISM) / "results" / "auto",
        category,
        release,
        releases.defaults().legacy_release,
        split=holdout.current(),
    )


def newest_autos(release: str | None = None) -> list[Path]:
    release = release or releases.defaults().default_release
    return [path for cat in ("A", "B") if (path := _latest(cat, release))]


def release_of(record: dict) -> str:
    return record_release(record, releases.defaults().legacy_release)
