"""Управление одним запуском. Каждый готовый ответ остаётся в штатных чекпойнтах."""

import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from harness.evaluation import orchestrate, store
from harness.experiments import registry
from harness.experiments.revisions import digest, preserve
from harness.utils.diagnostics import bind, log, scope
from harness.utils.json_io import write_json_atomic


@contextmanager
def runtime(values):
    previous = {k: os.environ.get(k) for k in values}
    try:
        os.environ.update(values)
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class Lifecycle:
    def __init__(self, plan, runner, notice):
        self.plan = plan
        self.runner = runner
        self.notice = notice
        self.stack = ExitStack()
        self.pending = []
        self.scored = {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.stack.close()

    def start(self, files, exp, runs):
        import fcntl

        self.files = files
        self.header = exp.model_dump()
        self.signal = files.parts / "stop"
        path = files.parts / "plan"
        if path.is_symlink():
            raise ValueError("Недопустимый путь плана")
        lock = self.stack.enter_context(path.open("a+", encoding="utf-8"))
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("Эксперимент уже запущен") from None
        new_plan = not path.stat().st_size
        if new_plan:
            import json

            json.dump(self.plan, lock)
            lock.flush()
        saved = registry.auto_path(registry.root() / "auto", exp.release, files.name)
        if saved.is_file():
            old = registry.read(saved)
            if old["experiment_id"] != files.name or registry.release_of(old) != exp.release:
                raise ValueError("Оценка относится к другому эксперименту")
            self.scored = {
                (g["task_id"], g["model_id"]): (
                    g.get("route") or {},
                    [
                        (r["run_index"], r.get("response_hash"), r.get("trial_sha256"))
                        for r in g["runs"]
                    ],
                )
                for g in old["tasks"]
            }
        write_json_atomic(
            files.parts / "execution",
            {
                "generation_concurrency": self.plan["concurrency"],
                "score_concurrency": self.plan["score_concurrency"],
                "score_mode": self.plan["score"],
            },
        )
        self.signal.unlink(missing_ok=True)
        if not files.summary.exists():
            files.save(exp)
        self.pool = self.stack.enter_context(ThreadPoolExecutor(max_workers=1))
        key = registry.short(files.name)
        bind(run_id=key, release=exp.release)
        log.info(
            "run_ready",
            extra={
                "run_id": key,
                "generation_workers": self.plan["concurrency"],
                "score_workers": self.plan["score_concurrency"],
                "score_mode": self.plan["score"],
            },
        )
        self.notice(key)
        if new_plan and not self.plan.get("mock") and not self.header.get("task_results"):
            from harness.experiments.endpoint_catalog import capture

            capture(files.parts, self.header)

    def stopped(self):
        return self.signal.exists() or any(f.done() and f.exception() for f in self.pending)

    def ready(self, pair):
        if self.plan["score"] == "parallel" and not self.stopped():
            self.pending.append(self.pool.submit(self.score, [pair]))

    def score(self, pairs):
        pairs = [
            p
            for p in pairs
            if self.scored.get((p.task_id, p.model_id))
            != (
                p.route,
                [
                    (r.run_index, r.response_hash, digest(r.model_dump()) if r.outcome else None)
                    for r in p.runs
                ],
            )
        ]
        if not pairs or self.signal.exists():
            return
        with scope(stage="scoring"):
            self._score_batch(pairs)

    def _score_batch(self, pairs):
        log.info("score_batch_started", extra={"pairs": len(pairs)})
        snapshot = {**self.header, "task_results": [p.model_dump() for p in pairs]}
        with TemporaryDirectory(dir=self.files.parts) as tmp:
            path = Path(tmp) / self.files.summary.name
            write_json_atomic(path, snapshot)
            result = orchestrate.run(
                path,
                self.plan["edition"],
                self.runner,
                concurrency=self.plan["score_concurrency"],
                event_path=registry.journals(self.files.summary, self.header["release"])[1],
            )
            store.save_result(result, task_id_set={p.task_id for p in pairs})
            log.info(
                "score_batch_saved",
                extra={"pairs": len(pairs), "count": sum(len(p.runs) for p in pairs)},
            )

    def finish(self, exp):
        for f in self.pending:
            f.result()
        if self.plan["score"] == "after" and not self.signal.exists():
            ready = [p for p in exp.task_results if p.runs and all(r.completed for r in p.runs)]
            if ready:
                self.score(ready)
        if self.files.manifest:
            path = registry.auto_path(registry.root() / "auto", exp.release, self.files.name)
            if path.is_file() and not exp.audit.get("missing"):
                with store._write_lock(path.parent):
                    current = registry.read(path)
                    if sum(len(g["runs"]) for g in current["tasks"]) == sum(
                        len(p.runs) for p in exp.task_results
                    ):
                        preserve(store.revisions(path), current, "evaluation.json")
        return self.files.summary


def stop(path):
    folder = registry.parts(path)
    if not registry.active(folder):
        raise ValueError("Нет активного запуска prism run")
    (folder / "stop").touch(exist_ok=False)
    return {"id": registry.short(path.stem), "status": "stopping"}


def execute(plan, generator, notice, resume=None):
    from harness.execute.runner import get_runner

    env = {"PRISM_RUNNER": plan["runner"]}
    with runtime(env):
        runner = None
        if plan["score"] != "later":
            runner = get_runner()
            if not runner.available():
                raise ValueError(f"Недоступен раннер {runner.name}")
        with Lifecycle(plan, runner, notice) as run:
            exp = generator.run_experiment(
                plan["category"],
                model_keys=plan["models"],
                task_ids=plan["tasks"],
                release=plan["release"],
                runs=plan["runs"],
                edition_name=plan["edition"],
                resume=resume,
                repeat_reason=plan.get("repeat_reason"),
                lifecycle=run,
            )
            path = run.finish(exp)
    return registry.inspect_run(path)
