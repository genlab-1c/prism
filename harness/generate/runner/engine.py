"""Оркестратор генерации: издание × модели → код кандидатов → experiment_*.json.

Поток на пару (задача, модель):
  кат. B — агент собирает контекст метаданных (AgenticContextLoader над синтетическим
           спеком) → контекст дописывается к системному промпту;
  N прогонов с seed (по capabilities модели) → хеш ответа → анализ детерминизма;
  сборка ExperimentResult в схеме скорера → запись JSON.

Операционная надёжность (слой поверх метрики, на баллы не влияет):
  • чекпойнт на пару — каждый готовый TaskResult сразу пишется в <exp>.parts/, финал
    собирается из частей. Падение на 60/100 → готовое не потеряно;
  • resume — повторный запуск с тем же именем дозапускает только недостающие/упавшие пары;
  • ретрай — транзиентный сбой сети повторяется с бэкоффом (retry.with_retry);
  • параллелизм — независимые пары идут пулом потоков (I/O-bound), кап на провайдера;
  • бюджет — живой счётчик стоимости с мягким капом (--max-cost) и предполётной оценкой.

Адаптеры инъектируются (adapter_factory) — в тестах подставляется сценарный адаптер,
поэтому весь конвейер проверяется офлайн, без сети и ключей. Реальный прогон —
adapter_factory по умолчанию (registry.build_adapter), нужны ключи в окружении.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from harness import PRISM
from harness.bank import holdout, releases
from harness.bank.conditions import load_conditions
from harness.bank.tasks import Task, load_tasks
from harness.experiments.paths import find_directory, journal
from harness.generate.config import load_edition, load_generation
from harness.schemas.generation import ModelEntry
from harness.utils import diagnostics as diag
from harness.utils.json_io import validate_journal
from harness.utils.runtime import runtime_snapshot
from harness.utils.yaml import read_yaml

from ..adapters.base import Adapter
from ..adapters.retry import with_retry
from ..context import ContextResult
from ..context.loader import AgenticContextLoader
from ..hashing import compare_hashes, compute_hash
from ..types import ChatMessage
from ..usage.budget import CostMeter, estimate_cost
from ..usage.pricing import PriceTable, load_pricing, rubles
from ..usage.requests import trial_adapter
from .checkpoints import Checkpoints, check_saved_attempts
from .events import GenerationEvents
from .plan import missing_attempts, prepare_plan
from .rebuild import rebuild
from .results import DeterminismResult, ExperimentResult, RunResult, TaskResult

AdapterFactory = Callable[[str, ModelEntry], Adapter]


def _default_factory(model_key: str, entry: ModelEntry) -> Adapter:
    from ..adapters.registry import build_adapter

    kwargs = {}
    if entry.hosting in ("local", "self-hosted"):
        env: dict[str, str] = {}
        # Локальный OpenAI-совместимый сервер (например, Strata) может требовать
        # Bearer-ключ; без него генерация получает 401. Берём ключ только для
        # openai_compat, остальным локальным адаптерам креды не передаём.
        if entry.access.adapter == "openai_compat":
            from harness.settings import credentials_env

            key = credentials_env().get("OPENAI_COMPAT_API_KEY")
            if key:
                env["OPENAI_COMPAT_API_KEY"] = key
        kwargs["env"] = env
    return build_adapter(
        entry.access.adapter,
        endpoint=entry.access.endpoint,
        reasoning_effort=entry.access.reasoning_effort,
        **kwargs,
    )


@dataclass
class RequestContext:
    """Одна пара модель × задача. Номер попытки совпадает с журналом запросов."""

    task_id: str
    journal: Path | None
    run: int = 0


class GenerationRunner:
    """Прогон генерации по конфигу prism (generation/* + tasks/)."""

    def __init__(
        self,
        adapter_factory: AdapterFactory = _default_factory,
        results_dir: Path | None = None,
        distractors: dict | None = None,
        concurrency: int | None = None,
        max_cost: float | None = None,
        retries: int | None = None,
        retry_base_delay: float = 2.0,
        sleep: Callable[[float], None] = time.sleep,
        verbose: bool = False,
        progress_factory=None,
        log=None,
        pricing: PriceTable | None = None,
        models: dict | None = None,
        params: dict | None = None,
    ):
        self.adapter_factory = adapter_factory
        self.results_dir = results_dir or (holdout.storage(PRISM) / "results")
        self._default_storage = self.results_dir if results_dir is None else None
        self.distractors = (
            distractors  # {n_registers,...} | None — добавить шумовые объекты в схему
        )
        self.max_cost = max_cost
        self.retries = retries
        self.retry_base_delay = retry_base_delay
        self._sleep = sleep
        self.verbose = verbose
        self.progress_factory = progress_factory
        self.log = log
        self.pricing = pricing or load_pricing()
        gen = load_generation()  # каталог/параметры можно переопределить (тесты)
        self._profiles = gen if params is None and models is None else None
        self.models = models if models is not None else gen.models
        self.params = params if params is not None else gen.params
        self.prompts = gen.prompts
        from harness.settings import execution_settings, worker_limit

        execution = execution_settings()
        self.concurrency = worker_limit(execution, "generation", concurrency)[0]
        # лимиты параллелизма на канал доступа (GigaChat/Yandex строже облака)
        self._provider_limits: dict[str, int] = {
            key: provider.concurrency for key, provider in execution.providers.items()
        }
        self._sems: dict[str, threading.Semaphore] = {
            name: threading.Semaphore(n) for name, n in self._provider_limits.items()
        }
        self._warned_prices: set[str] = set()
        self._lock = threading.Lock()
        self._observer = None
        self.show_details = False
        self.route_log_channel = "openrouter"
        self.route_settings: dict | None = None

    def _code_retries(self):
        return self.retries if self.retries is not None else self.params.get("retries", 3)

    def _prompt_snapshot(self, category):
        data = self.conditions.snapshot(category)
        if self.conditions.independent_trials:
            data["code_retries"] = self._code_retries()
            if category == "B":
                data["metadata_retries"] = AgenticContextLoader.DEFAULT_RETRIES
                data["metadata_max_tokens"] = (self.route_settings or {}).get(
                    "metadata_max_tokens"
                ) or self.conditions.metadata_max_tokens
        return data

    def _selection(
        self,
        category: str,
        model_keys: list[str] | None,
        task_ids: list[str] | None,
        release: str | None,
        runs: int | None,
    ) -> tuple[list[Task], list[str]]:
        """Расчёт бюджета и запуск используют один и тот же набор пар."""
        if runs is not None and (type(runs) is not int or runs < 1):
            raise ValueError("runs должен быть положительным целым числом")
        self.conditions = load_conditions(release)
        self.prompts = self.conditions.system
        if category not in self.prompts:
            raise ValueError(f"Нет промпта категории {category} в выпуске {release}")
        if self._profiles is not None:
            gen = self._profiles
            self.params = gen.profiles[release] if release else gen.params
        keys = list(self.models) if model_keys is None else list(model_keys)
        if not keys or set(keys) - self.models.keys():
            raise ValueError("Выберите модели из каталога")
        if len({self.models[k].id for k in keys}) != len(keys):
            raise ValueError("Модель указана несколько раз. Для повторов используйте runs")
        if self.conditions.independent_trials and len(
            {self.models[k].model_key or self.models[k].id for k in keys}
        ) != len(keys):
            raise ValueError("Для разных маршрутов одной модели нужны отдельные эксперименты")
        for key in keys:
            entry = self.models[key]
            if (
                entry.model_key == "gpt-oss-120b"
                and entry.provider == "openrouter"
                and entry.access.reasoning_effort not in (None, "low", "medium", "high")
            ):
                raise ValueError("GPT-OSS 120B поддерживает low, medium или high")
            ceiling = self.models[key].capabilities.get("max_output_tokens")
            if ceiling is not None and self._output_limit(key) > ceiling:
                raise ValueError(f"{key}: маршрут допускает только {ceiling} токенов ответа")
        tasks = [
            t
            for t in load_tasks(category=category, release=release)
            if task_ids is None or t.id in task_ids
        ]
        if not tasks or (task_ids and set(task_ids) - {t.id for t in tasks}):
            raise ValueError("В выбранном разделе нет запрошенных задач")
        if category == "B" and (self.route_settings or self.conditions.independent_trials):
            for key in keys:
                if self.models[key].access.adapter == "mock" and not self.route_settings:
                    continue
                if not self.models[key].capabilities.get("supports_tools"):
                    raise ValueError(f"{key}: для контролируемого поиска нужны вызовы инструментов")
        return tasks, keys

    # ── публичный API ────────────────────────────────────────────────────────
    def run_experiment(
        self,
        category: str,
        model_keys: list[str] | None = None,
        task_ids: list[str] | None = None,
        edition_name: str = "core",
        write: bool = True,
        resume: str | None = None,
        release: str | None = None,
        runs: int | None = None,
        repeat_reason: str | None = None,
        lifecycle=None,
    ) -> ExperimentResult:
        if release is None and holdout.current() == "open":
            defaults = releases.defaults()
            if defaults.default_release != defaults.legacy_release:
                release = defaults.default_release
        edition = load_edition(edition_name)
        if edition.mode != "single-shot":  # издание.mode — одна кодогенерация на прогон
            raise NotImplementedError(
                f"издание {edition_name}: mode={edition.mode!r} не реализован "
                f"(поддержан single-shot)"
            )
        tasks, keys = self._selection(category, model_keys, task_ids, release, runs)

        if holdout.current() != "open":
            holdout.inside(holdout.storage(PRISM), self.results_dir)
        if resume and Path(resume).name != resume:
            raise ValueError("resume принимает только имя эксперимента")
        exp_name = (
            resume
            or f"experiment_{category}_{(release or 'legacy')}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        )
        folder = find_directory(self.results_dir, exp_name) if resume else self.results_dir
        if resume and folder.parent == self.results_dir / "archive":
            raise ValueError("Архив выпуска доступен только для чтения. Начните новый эксперимент")
        files = Checkpoints(folder, exp_name)
        planned_runs = {k: runs or self._runs_for(k) for k in keys}
        runs_per = max(planned_runs.values(), default=0)
        task_hashes, audit, previous, started_at = prepare_plan(
            tasks,
            category=category,
            release=release,
            prompt=self.prompts.get(category, ""),
            prompt_profile=self._prompt_snapshot(category),
            planned_runs=planned_runs,
            repeat_reason=repeat_reason,
            distractors=self.distractors,
            resume=files if resume else None,
            route=self.route_settings,
            generation_routes={k: self._route(k) for k in keys if self.models[k].model_key},
        )
        if (
            write
            and audit.get("collection")
            and holdout.current() == "all"
            and not task_ids
            and any(self.models[k].access.adapter != "mock" for k in keys)
        ):
            from .extension import pin_inputs

            pin_inputs(self.results_dir, release, audit["collection"])
        if write and not resume:
            nested = (
                self.results_dir == self._default_storage and self.conditions.independent_trials
            )
            files = Checkpoints.reserve(
                self.results_dir, exp_name, release=release if nested else None
            )
            exp_name = files.name
        route_log = journal(files.summary, self.route_log_channel) if write else None
        if route_log and self.route_settings:
            validate_journal(route_log)
        exp = ExperimentResult(
            experiment_name=exp_name,
            audit=audit,
            prompt_profile=self._prompt_snapshot(category),
            category=category,
            release=release or "",
            task_hashes=task_hashes,
            timestamp=started_at or datetime.now().isoformat(),
            models_used=[self.models[k].name for k in keys],
            tasks_count=len(tasks),
            runs_per_task=runs_per,
        )

        if write and not resume and files.manifest:
            from harness.utils.json_io import write_json_atomic

            write_json_atomic(files.manifest, {**exp.model_dump(), "edition": edition_name})

        pairs = [(task, key) for task in tasks for key in keys]  # детерминированный порядок

        # resume: уже завершённые пары пропускаем, их стоимость учитываем в счётчике
        done: dict[tuple[str, str], TaskResult] = {}
        partial: dict[tuple[str, str], TaskResult] = {}
        meter = CostMeter(self.max_cost)
        if resume:
            if audit and previous.keys() - {(t.id, self.models[k].id) for t, k in pairs}:
                raise ValueError("В сводке есть пары вне плана генерации")
            for task, key in pairs:
                tr = files.load_part(task.id, key, model_id=self.models[key].id)
                recorded = previous.get((task.id, self.models[key].id))
                if recorded is not None:
                    check_saved_attempts(recorded, tr)
                if tr is not None:
                    if audit and len(tr.runs) > planned_runs[key]:
                        raise ValueError("Число попыток превышает план генерации")
                    if (audit or tr.route) and tr.route != self._pair_route(key):
                        raise ValueError(f"Изменился маршрут {key}, продолжение невозможно")
                    meter.add(tr.total_cost)
                    if len(tr.runs) >= planned_runs[key] and all(
                        r.completed for r in tr.runs[: planned_runs[key]]
                    ):
                        done[(task.id, key)] = tr
                    else:
                        partial[(task.id, key)] = tr
            if done:
                self._progress(
                    f"  resume {exp_name}: готово {len(done)}/{len(pairs)} пар, "
                    f"добираем {len(pairs) - len(done)}",
                    style="dim",
                )

        pending = [(t, k) for (t, k) in pairs if (t.id, k) not in done]
        if write:
            if resume:
                files.parts.mkdir(parents=True, exist_ok=True)
            if audit and not files.summary.exists():
                files.save(exp)

        if lifecycle:
            lifecycle.start(files, exp, planned_runs)
            for pair in done.values():
                lifecycle.ready(pair)

        prior = list(done.values()) + list(partial.values())
        done_runs = sum(sum(r.completed for r in tr.runs) for tr in prior)
        observer = (
            self.progress_factory(
                total_pairs=len(pairs),
                release=release or releases.defaults().default_release,
                details=self.show_details,
                subtitle=f"Задач {len(tasks)} · моделей {len(keys)} · повторов до {runs_per} · потоков {self.concurrency}",
                total_runs=sum(planned_runs[key] for _, key in pairs),
                done_pairs=len(done),
                done_runs=done_runs,
                tokens_input=sum(
                    r.tokens_input + r.context_tokens_input for tr in prior for r in tr.runs
                ),
                tokens_output=sum(
                    r.tokens_output + r.context_tokens_output for tr in prior for r in tr.runs
                ),
                cost=sum(tr.total_cost for tr in prior),
            )
            if self.progress_factory
            else None
        )
        events = (
            GenerationEvents(
                journal(files.summary, "events") if write else None,
                observer,
                len(done),
                done_runs,
            )
            if self.verbose or observer or lifecycle is not None
            else None
        )

        runtime = runtime_snapshot()

        def work(task: Task, key: str):
            entry = self.models[key]
            with diag.scope(task_id=task.id, model_id=entry.id, provider=entry.access.adapter):
                return work_pair(task, key)

        def work_pair(task: Task, key: str) -> tuple[tuple[str, str], TaskResult | None]:
            if meter.exceeded():  # кап исчерпан → новые пары не запускаем
                if meter.paused:
                    return (task.id, key), None
                diag.log.warning("budget_reached")
                self._progress(
                    f"  ○ пропуск {task.name} · {self.models[key].name}: "
                    f"бюджет ≈ {rubles(self.max_cost)} исчерпан",
                    style="dim",
                )
                return (task.id, key), None
            existing = partial.get((task.id, key))
            if events is not None:
                events.pair_start(task.id, task.name, key, self.models[key].name, planned_runs[key])
            sem = self._sems.get(self.models[key].access.adapter)
            if sem:
                sem.acquire()
            try:
                if (sem and meter.exceeded()) or (lifecycle and lifecycle.stopped()):
                    if events is not None:
                        events.pair_done(task.id, key, False)
                    return (task.id, key), None
                tr = self._run_pair(
                    task,
                    key,
                    self.models[key],
                    category,
                    edition.context,
                    runtime=runtime,
                    runs=runs,
                    existing=existing,
                    meter=meter,
                    checkpoint=(lambda result: files.save_part(key, result)) if write else None,
                    progress=events,
                    context=RequestContext(task.id, route_log),
                )
                if not tr.runs:
                    if events is not None:
                        events.pair_done(task.id, key, False)
                    return (task.id, key), None
            except Exception as e:  # noqa: BLE001 — пара упала жёстко: не роняем прогон
                diag.log.error("generation_exception", extra={"error_type": type(e).__name__})
                if events is not None:
                    events.stage(task.id, key, 0, "ошибка генерации")
                    events.pair_done(task.id, key, False)
                self._progress(
                    f"  ● {task.name} · {self.models[key].name}: {type(e).__name__} — проверьте контрольную точку",
                    style="red",
                )
                return (task.id, key), None
            finally:
                if sem:
                    sem.release()
            if not audit and not any(r.completed for r in tr.runs):
                if events is not None:
                    events.pair_done(task.id, key, False)
                self._progress(
                    f"  ● {task.name} · {self.models[key].name}: генерация не удалась",
                    style="yellow",
                )
                # Сохраняем расходы даже при отсутствии успешного ответа.
                recorded = tr.total_tokens or tr.total_cost or any(r.api_requests for r in tr.runs)
                return (task.id, key), tr if recorded else None
            if write:
                files.save_part(key, tr)
            if events is not None:
                events.pair_done(task.id, key, all(r.completed for r in tr.runs))
            if (
                lifecycle
                and len(tr.runs) == planned_runs[key]
                and all(r.completed for r in tr.runs)
            ):
                lifecycle.ready(tr)
            if any(r.outcome == "unresolved" for r in tr.runs):
                self._progress(
                    f"  ● {task.name} · {self.models[key].name}: требуется разбор исхода",
                    style="yellow",
                )
            else:
                self._progress(f"  ● {task.name} · {self.models[key].name}", style="green")
            return (task.id, key), tr

        results: dict[tuple[str, str], TaskResult] = {**done, **partial}
        if pending:
            self._observer = observer
            try:
                with events if events is not None else nullcontext():
                    with ThreadPoolExecutor(max_workers=self.concurrency) as pool:
                        for pkey, tr in pool.map(lambda p: work(*p), pending):
                            if tr is not None:
                                results[pkey] = tr
            finally:
                self._observer = None

        # сборка в исходном (детерминированном) порядке пар
        exp.task_results = [results[(t.id, k)] for (t, k) in pairs if (t.id, k) in results]
        if audit:
            exp.audit["missing"] = missing_attempts(audit, results)
        exp.calculate_totals()
        if write:
            files.save(exp)
        return exp

    def rebuild_from_parts(
        self, exp_name: str, category: str | None = None, write: bool = True
    ) -> ExperimentResult:
        """Собрать накопленные пары всех моделей без вызова адаптеров."""
        if holdout.current() != "open":
            holdout.inside(holdout.storage(PRISM), self.results_dir)
        folder = find_directory(self.results_dir, exp_name)
        if write and folder.parent == self.results_dir / "archive":
            raise ValueError("Нельзя перезаписать архив выпуска из неполных контрольных точек")
        return rebuild(
            Checkpoints(folder, exp_name),
            self.models,
            category,
            write=write,
        )

    def estimate(
        self,
        category: str,
        model_keys: list[str] | None = None,
        task_ids: list[str] | None = None,
        release: str | None = None,
        runs: int | None = None,
    ) -> dict:
        """Смета генерации кода без вызовов сети."""
        tasks, keys = self._selection(category, model_keys, task_ids, release, runs)
        max_tokens = int(self.params.get("max_tokens", 4096))
        pairs = [(self.models[k].id, runs or self._runs_for(k)) for _ in tasks for k in keys]
        limits = {self.models[k].id: self._output_limit(k) for k in keys}
        est = estimate_cost(self.pricing, pairs, max_tokens, output_limits=limits)
        est["routes"] = [self._route(key) for key in keys if self.models[key].model_key]
        est["prompt_profile"] = self._prompt_snapshot(category)
        est["pairs"] = len(pairs)
        est["attempts"] = sum(count for _, count in pairs)
        return est

    # ── одна пара (задача, модель) ─────────────────────────────────────────────
    def _pair_adapter(self, key: str, entry: ModelEntry, context: RequestContext) -> Adapter:
        return self.adapter_factory(key, entry)

    def _run_pair(
        self,
        task: Task,
        key: str,
        entry: ModelEntry,
        category: str,
        context_mode: str,
        runs: int | None = None,
        existing: TaskResult | None = None,
        checkpoint: Callable[[TaskResult], None] | None = None,
        *,
        context: RequestContext,
        meter: CostMeter,
        runtime: dict[str, str | None],
        progress: GenerationEvents | None = None,
    ) -> TaskResult:
        adapter = self._pair_adapter(key, entry, context)
        tr = existing or TaskResult(
            task_id=task.id,
            task_name=task.name,
            model_id=entry.id,
            model_name=entry.name,
            route=self._pair_route(key),
        )

        # доставка метаданных для B задаётся изданием (edition.context)
        seeds = self._seeds_for(key, entry)
        if runs is not None:
            seeds = (seeds + [None] * runs)[:runs]
        mp = self.params.get("model_params", {}).get(key, {})
        temperature = mp.get("temperature", 0.0)
        max_tokens = self._output_limit(key)

        def record(run: RunResult) -> None:
            # Стоимость старых попыток уже включена в счётчик при resume.
            if run.api_requests and run.api_requests[-1].get("status") == 402:
                meter.pause()
                self._progress("HTTP 402 · новые испытания приостановлены", style="yellow")
            tr.record_run(run)
            meter.add(run.cost_total + run.context_cost)
            if checkpoint:
                checkpoint(tr)

        hashes: list[str] = []
        for i, seed in enumerate(seeds):
            if i < len(tr.runs) and tr.runs[i].protected:
                if tr.runs[i].response_hash:
                    hashes.append(tr.runs[i].response_hash)
                continue
            if meter.exceeded():
                break
            context.run = i + 1
            diag.attempt(i + 1)
            if progress is not None:
                progress.stage(
                    task.id, key, i + 1, "исследует метаданные" if category == "B" else "пишет код"
                )
            # Сеанс продолжаем, а расходы объединяем один раз при записи результата.
            session_id = tr.runs[i].session_id if i < len(tr.runs) else None
            calls = []
            adapter = trial_adapter(
                adapter, entry.access.adapter, calls, entry.access.endpoint, session_id=session_id
            )
            ctx = None
            context_text = ""
            context_elapsed = 0.0
            # После аварийного выхода нельзя считать отправленный запрос незапущенным.
            # Сохраняем отдельную копию, не меняя результат до получения ответа.
            trial = dict(
                run_index=i,
                runtime=runtime,
                api_requests=calls,
                seed=seed,
                temperature=temperature,
                max_tokens=max_tokens,
                reasoning_effort=entry.access.reasoning_effort or "",
            )
            if checkpoint and self.conditions.independent_trials and category == "B":
                guard = RunResult(
                    **trial,
                    success=False,
                    outcome="unresolved",
                    error="исход запроса поиска неизвестен",
                    context_stop="interrupted",
                )
                checkpoint(tr.model_copy(update={"runs": [*tr.runs, guard]}))
            if category == "B":
                context_started = time.monotonic()

                def context_event(kind: str, data: dict, run_number: int = i + 1) -> None:
                    if progress is None:
                        return
                    if kind == "model_start":
                        progress.stage(
                            task.id,
                            key,
                            run_number,
                            f"Метаданные · раунд {data['iteration']}/{data['max_iterations']}",
                        )
                    elif kind == "model_done":
                        _, _, usage_cost = self._cost(
                            entry.id, data["tokens_input"], data["tokens_output"]
                        )
                        progress.usage(
                            task.id, key, data["tokens_input"], data["tokens_output"], usage_cost
                        )
                    elif kind == "tool_result":
                        progress.tool(task.id, key, data["summary"])
                    elif kind == "tool":
                        label = {
                            "list_objects": "список объектов",
                            "search_objects": "поиск объектов",
                            "get_object_structure": "структура",
                            "finish_research": "исследование завершено",
                        }.get(data["name"], data["name"])
                        obj = data.get("object", "")
                        progress.stage(
                            task.id, key, run_number, f"{label}: {obj}" if obj else label
                        )

                ctx = self._gather_context(
                    task,
                    entry,
                    adapter,
                    context_mode,
                    on_event=context_event if progress is not None else None,
                )
                context_elapsed = time.monotonic() - context_started
                context_text = ctx.context_text
                tr.context_loaded = tr.context_loaded or bool(ctx.objects_loaded)
                tr.context_objects = list(dict.fromkeys(tr.context_objects + ctx.objects_loaded))
                _, _, ctx_cost = self._cost(entry.id, ctx.tokens_input, ctx.tokens_output)
                if not ctx.success:
                    failed = RunResult(
                        run_index=i,
                        runtime=runtime,
                        api_requests=calls,
                        reasoning_effort=entry.access.reasoning_effort or "",
                        context_stop=ctx.stop_reason
                        if ctx.stop_reason in ("refused", "unresolved")
                        else "api_error",
                        outcome=("refused" if ctx.stop_reason == "refused" else "unresolved")
                        if self.conditions.independent_trials
                        else None,
                        context_trace=ctx.trace,
                        context_objects=ctx.objects_loaded,
                        context_tokens_total=ctx.tokens,
                        context_tokens_input=ctx.tokens_input,
                        context_tokens_output=ctx.tokens_output,
                        context_elapsed_time=context_elapsed,
                        context_cost=ctx_cost,
                        seed=seed,
                        temperature=temperature,
                        success=False,
                        error=f"поиск метаданных: {ctx.error}",
                        generated_at=datetime.now().isoformat(timespec="seconds"),
                    )
                    record(failed)
                    if progress is not None:
                        progress.run_done(task.id, key, i + 1, failed.completed)
                    continue
            if progress is not None:
                progress.stage(task.id, key, i + 1, "пишет решение")
            messages = self._build_messages(category, task.prompt, context_text)

            trial.update(
                generation_messages=[m.to_openai() for m in messages],
                context_stop=ctx.stop_reason if ctx else "",
                context_trace=ctx.trace if ctx else [],
                context_objects=ctx.objects_loaded if ctx else [],
                context_tokens_total=ctx.tokens if ctx else 0,
                context_tokens_input=ctx.tokens_input if ctx else 0,
                context_tokens_output=ctx.tokens_output if ctx else 0,
                context_elapsed_time=context_elapsed,
                context_cost=ctx_cost if ctx else 0.0,
            )
            if checkpoint and self.conditions.independent_trials:
                pending = tr.model_copy(update={"runs": list(tr.runs)})
                pending.record_run(
                    RunResult(
                        **trial,
                        success=False,
                        outcome="unresolved",
                        error="исход запроса генерации неизвестен",
                    )
                )
                checkpoint(pending)

            def report_retry(n: int, err: str, delay: float, run_number: int = i + 1) -> None:
                if progress is not None:
                    progress.stage(
                        task.id, key, run_number, f"повтор запроса {n} через {delay:.0f}с"
                    )
                self._progress(f"  ↻ {task.id}×{key} попытка {n} — пауза {delay:.0f}с", style="dim")

            def request_code(
                seed=seed, current_messages=messages, run_number=i + 1, client=adapter
            ):
                if progress:
                    progress.stage(task.id, key, run_number, "Генерация BSL · ожидание API")
                return client.chat(
                    entry.api_id or entry.id,
                    current_messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    seed=seed,
                )

            out = with_retry(
                request_code,
                independent_trials=self.conditions.independent_trials,
                retries=self._code_retries(),
                base_delay=self.retry_base_delay,
                sleep=self._sleep,
                on_retry=report_retry,
            )
            ci, co, ct = self._cost(entry.id, out.tokens_input, out.tokens_output)
            outcome = None
            if self.conditions.independent_trials:
                if out.success and out.content.strip():
                    outcome = "solution"
                elif out.success and out.refused:
                    outcome = "refused"
                elif (
                    out.success
                    and out.finish_reason in ("length", "max_tokens")
                    and not out.tool_calls
                ):
                    outcome = "token_limit"
                else:
                    outcome = "unresolved"
            run = RunResult(
                **trial,
                outcome=outcome,
                success=out.success and bool(out.content.strip()),
                response=out.content,
                tokens_input=out.tokens_input,
                tokens_output=out.tokens_output,
                tokens_total=out.tokens_total,
                tokens_reasoning=out.tokens_reasoning,
                tokens_cached=out.tokens_cached,
                tokens_cache_write=out.tokens_cache_write,
                reasoning=out.reasoning,
                finish_reason=out.finish_reason,
                system_fingerprint=out.system_fingerprint,
                cost_reported=out.cost_reported,
                elapsed_time=out.elapsed,
                cost_input=ci,
                cost_output=co,
                cost_total=ct,
                error=out.error
                if out.content.strip() or outcome in ("refused", "token_limit")
                else out.error or "пустой ответ модели",
                generated_at=datetime.now().isoformat(timespec="seconds"),
            )
            if run.success:
                run.response_hash = compute_hash(out.content)
                hashes.append(run.response_hash)
            record(run)
            if progress is not None:
                progress.usage(task.id, key, out.tokens_input, out.tokens_output, ct)
                progress.run_done(task.id, key, i + 1, run.completed)

        if hashes:
            stats = compare_hashes(hashes)
            tr.determinism = DeterminismResult(
                unique_responses=stats["unique_count"],
                hashes=hashes,
                **{
                    k: stats[k]
                    for k in ("total_runs", "match_rate", "most_common_hash", "most_common_count")
                },
            )
        return tr

    # ── вспомогательное ────────────────────────────────────────────────────────
    def _cost(self, model_id: str, tokens_in: int, tokens_out: int) -> tuple[float, float, float]:
        if not self.pricing.known(model_id):
            with self._lock:
                if model_id not in self._warned_prices:
                    self._warned_prices.add(model_id)
                    self._progress(
                        f"  ● нет цены для {model_id} в pricing.yaml — стоимость "
                        f"по этой модели не учтена",
                        style="yellow",
                    )
        return self.pricing.cost(model_id, tokens_in, tokens_out)

    def _gather_context(
        self,
        task: Task,
        entry: ModelEntry,
        adapter: Adapter,
        context_mode: str,
        on_event: Callable[[str, dict], None] | None = None,
    ):
        if context_mode != "agentic":  # издание core — agentic; прочие режимы — план
            raise NotImplementedError(f"context={context_mode!r} не реализован (поддержан agentic)")
        # без поддержки инструментов навигация по метаданным невозможна → без контекста
        if not entry.capabilities.get("supports_tools"):
            return ContextResult(success=True, stop_reason="no_tools")
        spec = read_yaml(task.dir / "config_spec.yaml")
        if self.distractors:
            from harness.synthconfig import add_distractors

            spec = add_distractors(spec, **self.distractors)
        budget = int(
            entry.capabilities.get("context_window", 15000)
        )  # бюджет контекста — из окна модели
        from ..context.registry import strategy_for

        context = self.conditions.context
        if not context or not self.conditions.discovery:
            raise ValueError("Отсутствует профиль поиска для категории B")
        loader_type, provider = strategy_for(context.strategy)
        loader = loader_type(
            adapter,
            provider(spec),
            entry.api_id or entry.id,
            system_prompt=self.conditions.search,
            user_template=self.conditions.discovery.metadata_user,
            temperature=context.limits.temperature,
            max_context_chars=budget,
            max_tokens=self.conditions.metadata_max_tokens,
            independent_trials=self.conditions.independent_trials,
            max_iterations=task.metadata_search.rounds,
            max_objects=task.metadata_search.structures,
            unique_structures=task.metadata_search.unique_structures,
            on_event=on_event,
        )
        return loader.load(task.prompt)

    def _build_messages(
        self, category: str, task_prompt: str, context_text: str
    ) -> list[ChatMessage]:
        system = self.prompts[category]
        if not system.strip():
            raise ValueError(f"Пустой системный промпт категории {category}")
        if context_text:
            system = f"{system}\n\n# Метаданные конфигурации:\n{context_text}"
        return [ChatMessage.system(system), ChatMessage.user(task_prompt)]

    def _pair_route(self, key):
        if self.route_settings or (
            self.conditions.independent_trials and self.models[key].model_key
        ):
            return self._route(key)
        return self.models[key].route_snapshot()

    def _route(self, key):
        return dict(
            **self.models[key].route_snapshot(),
            capabilities=self.models[key].capabilities,
            max_tokens=self._output_limit(key),
            temperature=self.params.get("model_params", {}).get(key, {}).get("temperature", 0.0),
        )

    def _output_limit(self, key: str) -> int:
        params = self.params.get("model_params", {}).get(key, {})
        return int(params.get("max_tokens") or self.params.get("max_tokens", 4096))

    def _seeds_for(self, key: str, entry: ModelEntry) -> list[int | None]:
        """Список seed по прогонам: seeds из params, если модель их поддерживает; иначе [None]*runs."""
        mp = self.params.get("model_params", {}).get(key, {})
        supports = entry.capabilities.get("supports_seed", False)
        seeds = mp.get("seeds")
        if seeds and supports:
            return list(seeds)
        runs = mp.get("runs") or (len(seeds) if seeds else 1)
        return [None] * runs

    def _runs_for(self, key: str) -> int:
        mp = self.params.get("model_params", {}).get(key, {})
        return len(mp["seeds"]) if mp.get("seeds") else (mp.get("runs") or 1)

    def _progress(self, msg: str, style: str | None = None) -> None:
        if not self.verbose:
            return
        if self.log:
            self.log(msg, style, self._observer)
