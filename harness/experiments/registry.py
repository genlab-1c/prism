"""Локальные эксперименты. Чтение не запускает модели и инструменты оценки."""

import json
import re
from datetime import datetime
from hashlib import sha256

from harness.bank import holdout
from harness.evaluation.orchestrate import release_of
from harness.evaluation.results import auto_path
from harness.experiments import paths
from harness.experiments.repetition import repeated_reasoning, repetition_signals
from harness.experiments.revisions import check_manifest, digest
from harness.generate.usage.pricing import RUB_PER_USD
from harness.stats.leaderboard import ranked_models


def root():
    return holdout.storage() / "results"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def short(name):
    return sha256(name.encode()).hexdigest()[:10]


def summaries():
    return sorted(
        (p for p in paths.summaries(root()) if p.is_file()), key=lambda p: p.name, reverse=True
    )


def find(key):
    found = [p for p in summaries() if key in (short(p.stem), p.stem, p.name)]
    if len(found) != 1:
        raise ValueError(
            "Укажите однозначный ID из prism experiments в том же разделе (--split open, all или holdout)"
        )
    return found[0]


def parts(path):
    folder = path.with_suffix(".parts")
    if folder.is_symlink():
        raise ValueError("Ссылка вместо каталога эксперимента")
    if (folder / "plan").is_symlink():
        raise ValueError("Недопустимая ссылка на план")
    return folder


def active(folder):
    if not (folder / "plan").is_file():
        return False
    import fcntl

    with (folder / "plan").open() as f:
        try:
            fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


def journals(path, release):
    score = auto_path(root() / "auto", release, path.stem).with_name(
        path.stem + ".score.events.jsonl"
    )
    if paths.is_run(path):
        return paths.journal(path, "events"), paths.journal(path, "score.events")
    return path.with_suffix(".events.jsonl"), score


def events(path, release, offsets):
    for source, file in zip(("generation", "score"), journals(path, release), strict=True):
        if not file.is_file() or file.is_symlink():
            continue
        holdout.inside(root(), file)
        with file.open("rb") as stream:
            stream.seek(offsets.get(source, 0))
            for line in stream:
                if not line.endswith(b"\n"):
                    break
                offsets[source] = offsets.get(source, 0) + len(line)
                event = json.loads(line)
                if str(event.get("stage", "")).startswith("ошибка:"):
                    event["stage"] = "ошибка генерации"
                yield {"source": source, **event}


def ranking(record):
    return [
        dict(model=name, scores=scores, attempts=n) for name, scores, n in ranked_models(record)
    ]


def _guard(run):
    return (
        run.get("outcome") == "unresolved"
        and not run.get("generated_at")
        and run.get("error")
        in ("исход запроса поиска неизвестен", "исход запроса генерации неизвестен")
    )


def _incident(run, history):
    """Диагностика без текста ответа, содержимого задания и сообщений провайдера."""
    if run.get("outcome") != "unresolved":
        return None
    if _guard(run):
        return (
            "interrupted_search" if run.get("context_stop") == "interrupted" else "interrupted_code"
        )
    last = history[-1] if history else {}
    if last.get("status") == 402:
        return "http_402"
    if last.get("error_type") == "RuntimeError" and (run.get("error") or "").endswith(": Budget"):
        return "budget_guard"
    if last.get("error_type") == "ValueError" and (run.get("error") or "").endswith(
        ": Unknown cost"
    ):
        return "unknown_cost"
    return "unknown"


def _live_requests(path, release, running, guards):
    """Отделяем активные попытки от расходов, сохранённых до прерывания."""
    pending = {}
    waiting = {}
    last = {}
    if running and guards:
        for event in events(path, release, {}):
            if event["source"] != "generation":
                continue
            key = event.get("task_id"), event.get("model_key")
            if event["event"] == "resume_start":
                pending.clear()
                waiting.clear()
            elif event["event"] == "stage" and event.get("run"):
                pending[key] = event["run"]
                waiting.pop(key, None)
                stage = event.get("stage", "")
                if "ожидание API" in stage or stage.startswith("Метаданные · раунд"):
                    waiting[key] = event.get("at")
            elif event["event"] == "usage":
                waiting.pop(key, None)
            elif event["event"] in ("run_done", "pair_done"):
                pending.pop(key, None)
                waiting.pop(key, None)
    if guards:
        for channel in ("openrouter", "aitunnel"):
            log = paths.journal(path, channel)
            if not log.is_file() or log.is_symlink():
                continue
            holdout.inside(root(), log)
            with log.open("rb") as stream:
                for line in stream:
                    if not line.endswith(b"\n"):
                        break
                    call = json.loads(line)
                    if call.get("status") == 200:
                        last = dict(
                            stage=call.get("stage"),
                            input_tokens=call.get("tokens_input"),
                            output_tokens=call.get("tokens_output"),
                            seconds=call.get("elapsed_s"),
                        )
                    key = call.get("task_id"), call.get("model_key"), call.get("run")
                    if key in guards:
                        guards[key].append(call)
    timers = []
    for stamp in waiting.values():
        if stamp:
            start = datetime.fromisoformat(stamp)
            timers.append(max(0, int((datetime.now(start.tzinfo) - start).total_seconds())))
    return pending, last, sorted(timers, reverse=True)


def _usage(attempts, calls, estimate, rate, missing_history):
    usd = rub = 0.0
    known = 0
    for call in calls:
        if call.get("cost_usd") is not None:
            usd += call["cost_usd"]
        elif call.get("cost_rub") is not None:
            rub += call["cost_rub"]
        else:
            continue
        known += 1
    complete = bool(calls) and known == len(calls) and not missing_history
    tokens = sum(a["tokens"] for a in attempts)
    search = sum(a["search_tokens"] for a in attempts)
    return dict(
        tokens=tokens,
        search_tokens=search,
        code_tokens=tokens - search,
        requests=len(calls),
        priced_requests=known,
        reported_usd=round(usd, 12),
        reported_rub=round(rub, 8),
        cost_source="api" if complete else "partial" if known else "estimate",
        estimate_rub=round(estimate * rate, 5),
        cost_rub=round(usd * rate + rub if known else estimate * rate, 5),
    )


def inspect_run(path, *, details=False, diagnose=False):
    data = read(path)
    check_manifest(path, data)
    holdout.check_record(data)
    if data["experiment_name"] != path.stem:
        raise ValueError("Имя эксперимента не совпадает с файлом")
    release = release_of(data)
    folder = parts(path)
    managed = (folder / "plan").is_file()
    running = active(folder)
    checkpoint_keys = {}
    pairs = {(g["task_id"], g["model_id"]): g for g in data["task_results"]}
    if managed or (data.get("audit") and folder.is_dir()):
        for file in folder.glob("*__*.json"):
            if file.is_symlink():
                raise ValueError("Ссылка вместо контрольной точки")
            pair = read(file)
            if pair["task_id"] not in data["task_hashes"]:
                continue
            pairs[pair["task_id"], pair["model_id"]] = pair
            checkpoint_keys[pair["task_id"], pair["model_id"]] = file.stem.removeprefix(
                pair["task_id"] + "__"
            )
    auto = auto_path(root() / "auto", release, path.stem)
    if not auto.exists():
        auto = auto.parent.parent / auto.name
    result = read(auto) if auto.is_file() else {"tasks": []}
    if auto.is_file():
        holdout.check_record(result)
        if result["experiment_id"] != path.stem or release_of(result) != release:
            raise ValueError("Оценка относится к другому эксперименту")
    scores = {
        (g["task_id"], g["model_id"], r["run_index"]): r for g in result["tasks"] for r in g["runs"]
    }
    planned = (data.get("audit") or {}).get("planned_runs")
    total = data["tasks_count"] * (
        sum(planned.values()) if planned else len(data["models_used"]) * data["runs_per_task"]
    )
    if managed:
        plan = read(folder / "plan")
        if plan.get("runs"):
            total = data["tasks_count"] * len(data["models_used"]) * plan["runs"]
    guards = {
        (key[0], model_key, r["run_index"] + 1): []
        for key, model_key in checkpoint_keys.items()
        for r in pairs[key]["runs"]
        if _guard(r)
    }
    live, last_request, waiting = _live_requests(path, release, running, guards)
    unresolved = http_402 = without_code = 0
    attempts = []
    calls = []
    missing_history = False
    settled = []
    latest = None
    latest_at = ""
    for (task, model), g in pairs.items():
        finished = []
        key = task, checkpoint_keys.get((task, model))
        for r in g["runs"]:
            i = r["run_index"]
            journal = guards.get((*key, i + 1))
            pending = journal is not None and live.get(key) == i + 1
            if not pending:
                finished.append(r)
                if r.get("outcome") == "unresolved":
                    unresolved += 1
                    history = journal or r.get("api_requests") or []
                    if history and history[-1].get("status") == 402:
                        http_402 += 1
                elif r.get("outcome") in ("token_limit", "refused"):
                    without_code += 1
            s = scores.get((task, model, i), {})
            if s.get("trial_sha256") and digest(r) != s["trial_sha256"]:
                raise ValueError("Оценка относится к другому испытанию")
            if (
                s.get("response_hash")
                and r.get("response_hash")
                and s["response_hash"] != r["response_hash"]
            ):
                raise ValueError("Оценка относится к другому ответу")
            ok = bool(r.get("success", True) and r.get("response", "").strip())
            context = r.get("context_tokens_total") or r.get("context_tokens_input", 0) + r.get(
                "context_tokens_output", 0
            )
            requests = r.get("api_requests") or r.get("openrouter_requests") or []
            code = r.get("tokens_total", 0)
            if journal:
                # Журнал обновляется после каждого HTTP-ответа, раньше контрольной точки.
                # Используем один источник, чтобы не прибавить поиск дважды.
                requests = journal
                context = code = 0
                for call in requests:
                    amount = (call.get("tokens_input") or 0) + (call.get("tokens_output") or 0)
                    if call["stage"] == "metadata":
                        context += amount
                    else:
                        code += amount
            calls.extend(requests)
            if not requests and (code or context or r.get("cost_total") or r.get("context_cost")):
                missing_history = True
            if not pending and (r.get("generated_at") or "") > latest_at:
                latest_at = r["generated_at"]
                latest = dict(
                    tokens=code + context,
                    search_tokens=context,
                    code_tokens=code,
                    output_tokens=r.get("tokens_output", 0),
                    reasoning_tokens=r.get("tokens_reasoning"),
                    outcome=r.get("outcome"),
                    finish_reason=r.get("finish_reason"),
                    seconds=round(r.get("elapsed_time", 0) + r.get("context_elapsed_time", 0), 1),
                )
            loop = (
                repeated_reasoning(r)
                if (details or diagnose) and not pending and not running
                else None
            )
            attempts.append(
                dict(
                    task=task,
                    model=g["model_name"],
                    run=i + 1,
                    success=ok,
                    outcome=r.get("outcome"),
                    finish_reason=r.get("finish_reason"),
                    incident=None if pending else _incident(r, requests),
                    repeated_reasoning_share=loop,
                    repetitions=repetition_signals(r) if details and not pending else [],
                    scores=s.get("scores"),
                    tokens=code + context,
                    in_progress=pending,
                    search_tokens=context,
                    trace=r.get("discovery", {}),
                )
            )
        if finished:
            settled.append({**g, "runs": finished})
    in_progress = sum(a["in_progress"] for a in attempts)
    done = sum(a["success"] or a["outcome"] in ("refused", "token_limit") for a in attempts)
    scored = sum(a["scores"] is not None for a in attempts)
    cost = sum(g.get("total_cost", 0) for g in pairs.values())
    state = (
        "stopping"
        if running and (folder / "stop").exists()
        else "running"
        if running
        else "incomplete"
        if done < total
        else "completed"
        if scored == total
        else "generated"
        if not scored
        else "partially_scored"
    )
    summary = dict(
        id=short(path.stem),
        experiment=path.stem,
        release=release,
        category=data["category"],
        status=state,
        timestamp=data["timestamp"],
        managed=managed,
        generation=dict(
            total=total,
            completed=done,
            in_progress=in_progress,
            failed=len(attempts) - done - in_progress,
            unresolved=unresolved,
            http_402=http_402,
            without_code=without_code,
            unstarted=total - len(attempts),
        ),
        evaluation=dict(completed=scored, total=total),
        usage=_usage(attempts, calls, cost, data.get("rub_per_usd", RUB_PER_USD), missing_history),
    )
    if waiting:
        summary["waiting_api_seconds"] = waiting
    if (diagnose or details) and not running:
        summary["reasoning_repeats"] = sum(
            a["repeated_reasoning_share"] is not None for a in attempts
        )
    if last_request:
        summary["last_request"] = last_request
    if latest:
        summary["last_attempt"] = latest
    from harness.evaluation.inference import audit_routes

    routes = audit_routes({**data, "task_results": settled})
    execution = folder / "execution"
    if managed and execution.is_file() and not execution.is_symlink():
        settings = read(execution)
        summary["execution"] = {
            key: settings[key]
            for key in ("generation_concurrency", "score_concurrency", "score_mode")
        }
    if routes:
        summary["inference_audit"] = routes
    if details:
        summary.update(attempts=attempts, ranking=ranking(result))
    return summary


def catalog(release=None):
    rows = []
    for path in summaries():
        if not re.fullmatch(r"experiment_[AB]_[\w.-]+", path.stem):
            continue
        if release and release_of(read(path)) != release:
            continue
        rows.append(inspect_run(path))
    return sorted(rows, key=lambda x: (x["status"] == "running", x["timestamp"]), reverse=True)
