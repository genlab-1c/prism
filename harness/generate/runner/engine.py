"""Оркестратор генерации: издание × модели → код кандидатов → results/experiment_*.json.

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

import json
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
from harness.bank.tasks import Task, load_tasks
from harness.generate.config import load_edition, load_generation
from harness.schemas.generation import ModelEntry
from harness.utils.json_io import validate_journal
from harness.utils.runtime import runtime_snapshot
from harness.utils.yaml import read_yaml

from ..adapters.base import Adapter
from ..adapters.retry import with_retry
from ..context import AgenticContextLoader, ContextResult, SpecMetadataProvider
from ..hashing import compare_hashes, compute_hash
from ..types import ChatMessage
from ..usage.budget import CostMeter, estimate_cost
from ..usage.pricing import PriceTable, load_pricing, rubles
from ..usage.requests import trial_adapter
from .checkpoints import Checkpoints
from .events import GenerationEvents
from .plan import prepare_plan
from .results import DeterminismResult, ExperimentResult, RunResult, TaskResult

AdapterFactory = Callable[[str, ModelEntry], Adapter]


def _default_factory(model_key: str, entry: ModelEntry) -> Adapter:
    from ..adapters.registry import build_adapter

    return build_adapter(
        entry.access.adapter,
        endpoint=entry.access.endpoint,
        reasoning_effort=entry.access.reasoning_effort,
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
        retries: int = 3,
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
        self.models = models if models is not None else gen.models
        self.params = params if params is not None else gen.params
        self.prompts = gen.prompts  # {категория: system-текст}
        self.concurrency = concurrency or int(self.params.get("concurrency", 4))
        # лимиты параллелизма на канал доступа (GigaChat/Yandex строже облака)
        self._provider_limits: dict[str, int] = dict(self.params.get("provider_concurrency", {}))
        self._sems: dict[str, threading.Semaphore] = {
            name: threading.Semaphore(n) for name, n in self._provider_limits.items()
        }
        self._warned_prices: set[str] = set()
        self._lock = threading.Lock()
        self._observer = None
        self.show_details = False
        self.route_settings: dict | None = None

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
        keys = list(self.models) if model_keys is None else list(model_keys)
        if not keys or set(keys) - self.models.keys():
            raise ValueError("Выберите модели из каталога")
        if len({self.models[k].id for k in keys}) != len(keys):
            raise ValueError("Модель указана несколько раз. Для повторов используйте runs")
        tasks = [
            t
            for t in load_tasks(category=category, release=release)
            if task_ids is None or t.id in task_ids
        ]
        if not tasks or (task_ids and set(task_ids) - {t.id for t in tasks}):
            raise ValueError("В выбранном разделе нет запрошенных задач")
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
        files = Checkpoints(self.results_dir, exp_name)
        planned_runs = {k: runs or self._runs_for(k) for k in keys}
        runs_per = max(planned_runs.values(), default=0)
        task_hashes, audit = prepare_plan(
            tasks,
            category=category,
            release=release,
            prompt=self.prompts.get(category, ""),
            planned_runs=planned_runs,
            repeat_reason=repeat_reason,
            distractors=self.distractors,
            resume=files if resume else None,
            route=self.route_settings,
        )
        route_log = self.results_dir / f"{exp_name}.openrouter.jsonl" if write else None
        if route_log and self.route_settings:
            validate_journal(route_log)
        exp = ExperimentResult(
            experiment_name=exp_name,
            audit=audit,
            category=category,
            release=release or "",
            task_hashes=task_hashes,
            timestamp=datetime.now().isoformat(),
            models_used=[self.models[k].name for k in keys],
            tasks_count=len(tasks),
            runs_per_task=runs_per,
        )

        parts_dir = files.parts
        pairs = [(task, key) for task in tasks for key in keys]  # детерминированный порядок

        # resume: уже завершённые пары пропускаем, их стоимость учитываем в счётчике
        done: dict[tuple[str, str], TaskResult] = {}
        partial: dict[tuple[str, str], TaskResult] = {}
        meter = CostMeter(self.max_cost)
        if resume:
            for task, key in pairs:
                tr = files.load_part(task.id, key, model_id=self.models[key].id)
                if tr is not None:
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
            parts_dir.mkdir(parents=True, exist_ok=True)
            if audit and not files.summary.exists():
                files.save(exp)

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
                self.results_dir / f"{exp_name}.events.jsonl" if write else None,
                observer,
                len(done),
                done_runs,
            )
            if self.verbose or observer
            else None
        )

        runtime = runtime_snapshot()

        def work(task: Task, key: str) -> tuple[tuple[str, str], TaskResult | None]:
            if meter.exceeded():  # кап исчерпан → новые пары не запускаем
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
                if sem and meter.exceeded():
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
                if events is not None:
                    events.stage(task.id, key, 0, f"ошибка: {str(e)[:55]}")
                    events.pair_done(task.id, key, False)
                self._progress(
                    f"  ● {task.name} · {self.models[key].name}: {e} — resume повторит",
                    style="red",
                )
                return (task.id, key), None
            finally:
                if sem:
                    sem.release()
            if not audit and not any(r.completed for r in tr.runs):
                err = tr.runs[0].error if tr.runs else "нет прогонов"
                if events is not None:
                    events.pair_done(task.id, key, False)
                self._progress(
                    f"  ● {task.name} · {self.models[key].name}: генерация не удалась ({err})",
                    style="yellow",
                )
                # Сохраняем расходы даже при отсутствии успешного ответа.
                recorded = tr.total_tokens or tr.total_cost or any(r.api_requests for r in tr.runs)
                return (task.id, key), tr if recorded else None
            if write:
                files.save_part(key, tr)
            if events is not None:
                events.pair_done(task.id, key, all(r.completed for r in tr.runs))
            self._progress(f"  ● {task.name} · {self.models[key].name}", style="green")
            return (task.id, key), tr

        results: dict[tuple[str, str], TaskResult] = {**done, **partial}
        if pending:
            self._observer = observer
            try:
                with events if events is not None else nullcontext():
                    with ThreadPoolExecutor(max_workers=max(1, self.concurrency)) as pool:
                        for pkey, tr in pool.map(lambda p: work(*p), pending):
                            if tr is not None:
                                results[pkey] = tr
            finally:
                self._observer = None

        # сборка в исходном (детерминированном) порядке пар
        exp.task_results = [results[(t.id, k)] for (t, k) in pairs if (t.id, k) in results]
        if audit:
            exp.audit["missing"] = [
                {"task": t.id, "model": key, "run_index": i, "reason": "no_successful_response"}
                for t, key in pairs
                for i in range(audit["planned_runs"][key])
                if (t.id, key) not in results
                or i >= len(results[t.id, key].runs)
                or not results[t.id, key].runs[i].completed
            ]
        exp.calculate_totals()
        if write:
            files.save(exp)
        return exp

    def rebuild_from_parts(
        self, exp_name: str, category: str | None = None, write: bool = True
    ) -> ExperimentResult:
        """Пересобрать experiment_*.json из ВСЕХ чекпойнтов <exp>.parts/, без сети.

        Зачем: resume и обычный прогон кладут в рулон-json только пары своих --models
        (сборка из pairs), тогда как .parts хранят все накопленные пары. После
        дозапуска новых моделей рулон перестаёт отражать полный состав — эта команда
        приводит его к полному набору с диска. Источник правды — .parts.

        Порядок пар — как в боевой сборке: задачи в порядке банка, модели в порядке
        каталога; пары вне каталога/банка уходят в хвост по имени файла."""
        files = Checkpoints(self.results_dir, exp_name)
        parts_dir = files.parts
        if not parts_dir.is_dir():
            raise FileNotFoundError(f"нет каталога чекпойнтов: {parts_dir}")

        if category is None:  # из имени: experiment_<cat>_<timestamp>
            bits = exp_name.split("_")
            category = bits[1] if len(bits) > 1 else ""

        existing = files.summary
        timestamp = datetime.now().isoformat()
        audit = {}
        release = ""
        task_hashes = {}
        if existing.exists():
            try:
                metadata = json.loads(existing.read_text(encoding="utf-8"))
                timestamp = metadata.get("timestamp", timestamp)
                audit = metadata.get("audit", {})
                release = metadata.get("release", "")
                task_hashes = metadata.get("task_hashes", {})
            except (ValueError, OSError) as exc:
                raise ValueError("Не удалось прочитать манифест эксперимента") from exc
        holdout.check_record({"audit": audit})
        task_order = {
            t.id: i
            for i, t in enumerate(
                load_tasks(category=category, release=release or releases.defaults().legacy_release)
            )
        }
        key_order = {k: i for i, k in enumerate(self.models)}
        big = len(task_order) + len(key_order) + 1  # незнакомые — в хвост

        loaded: list[tuple[int, int, str, str, TaskResult]] = []
        for path in parts_dir.glob("*.json"):
            task_id, sep, key = path.stem.partition("__")
            if not sep:  # не наш формат имени <task>__<key>.json
                continue
            tr = files.load_part(task_id, key)
            if tr is not None:
                loaded.append(
                    (task_order.get(task_id, big), key_order.get(key, big), task_id, key, tr)
                )
        loaded.sort(key=lambda r: (r[0], r[1], r[2], r[3]))

        seen = {r[3] for r in loaded}
        models_used = [self.models[k].name for k in self.models if k in seen]
        for r in loaded:  # модели вне каталога — по имени из чекпойнта, в хвост
            if r[3] not in self.models and r[4].model_name not in models_used:
                models_used.append(r[4].model_name)

        exp = ExperimentResult(
            experiment_name=exp_name,
            audit=audit,
            category=category,
            release=release,
            task_hashes=task_hashes,
            timestamp=timestamp,
            models_used=models_used,
            tasks_count=len({r[2] for r in loaded}),
            runs_per_task=max((len(r[4].runs) for r in loaded), default=0),
        )
        exp.task_results = [r[4] for r in loaded]
        exp.calculate_totals()
        if write:
            files.save(exp)
        return exp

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
        est["pairs"] = len(pairs)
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
            task_id=task.id, task_name=task.name, model_id=entry.id, model_name=entry.name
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
            tr.record_run(run)
            meter.add(run.cost_total + run.context_cost)
            if checkpoint:
                checkpoint(tr)

        hashes: list[str] = []
        for i, seed in enumerate(seeds):
            if i < len(tr.runs) and tr.runs[i].completed:
                if tr.runs[i].response_hash:
                    hashes.append(tr.runs[i].response_hash)
                continue
            if meter.exceeded():
                break
            context.run = i + 1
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
                        context_stop="api_error",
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
                        progress.run_done(task.id, key, i + 1, False)
                    continue
            if progress is not None:
                progress.stage(task.id, key, i + 1, "пишет решение")
            messages = self._build_messages(category, task.prompt, context_text)

            def report_retry(n: int, err: str, delay: float, run_number: int = i + 1) -> None:
                if progress is not None:
                    progress.stage(
                        task.id, key, run_number, f"повтор запроса {n} через {delay:.0f}с"
                    )
                self._progress(
                    f"  ↻ {task.id}×{key} попытка {n}: {err} — пауза {delay:.0f}с", style="dim"
                )

            def request_code(
                seed=seed, current_messages=messages, run_number=i + 1, client=adapter
            ):
                if progress:
                    progress.stage(task.id, key, run_number, "Генерация BSL · ожидание API")
                return client.chat(
                    entry.id,
                    current_messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    seed=seed,
                )

            out = with_retry(
                request_code,
                retries=self.retries,
                base_delay=self.retry_base_delay,
                sleep=self._sleep,
                on_retry=report_retry,
            )
            ci, co, ct = self._cost(entry.id, out.tokens_input, out.tokens_output)
            run = RunResult(
                run_index=i,
                runtime=runtime,
                api_requests=calls,
                generation_messages=[m.to_openai() for m in messages],
                context_stop=ctx.stop_reason if ctx else "",
                context_trace=ctx.trace if ctx else [],
                context_objects=ctx.objects_loaded if ctx else [],
                context_tokens_total=ctx.tokens if ctx else 0,
                context_tokens_input=ctx.tokens_input if ctx else 0,
                context_tokens_output=ctx.tokens_output if ctx else 0,
                context_elapsed_time=context_elapsed,
                context_cost=ctx_cost if ctx else 0.0,
                seed=seed,
                temperature=temperature,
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
                error=out.error if out.content.strip() else out.error or "пустой ответ модели",
                max_tokens=max_tokens,
                reasoning_effort=entry.access.reasoning_effort or "",
                generated_at=datetime.now().isoformat(timespec="seconds"),
            )
            if run.completed:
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
        loader = AgenticContextLoader(
            adapter,
            SpecMetadataProvider(spec),
            entry.id,
            max_context_chars=budget,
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
