"""Локальные эксперименты. Чтение не запускает модели и инструменты оценки."""

import json
import re
from hashlib import sha256

from harness.bank import holdout
from harness.evaluation.orchestrate import release_of
from harness.evaluation.results import auto_path
from harness.experiments import paths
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
        raise ValueError("Укажите однозначный ID из prism experiments")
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


def inspect_run(path, *, details=False):
    data = read(path)
    check_manifest(path, data)
    holdout.check_record(data)
    if data["experiment_name"] != path.stem:
        raise ValueError("Имя эксперимента не совпадает с файлом")
    release = release_of(data)
    folder = parts(path)
    managed = (folder / "plan").is_file()
    running = active(folder)
    pairs = {(g["task_id"], g["model_id"]): g for g in data["task_results"]}
    if managed or (data.get("audit") and folder.is_dir()):
        for file in folder.glob("*__*.json"):
            if file.is_symlink():
                raise ValueError("Ссылка вместо контрольной точки")
            pair = read(file)
            if pair["task_id"] not in data["task_hashes"]:
                continue
            pairs[pair["task_id"], pair["model_id"]] = pair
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
    attempts = []
    for (task, model), g in pairs.items():
        for r in g["runs"]:
            i = r["run_index"]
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
            attempts.append(
                dict(
                    task=task,
                    model=g["model_name"],
                    run=i + 1,
                    success=ok,
                    outcome=r.get("outcome"),
                    scores=s.get("scores"),
                    tokens=r.get("tokens_total", 0) + context,
                    search_tokens=context,
                    trace=r.get("discovery", {}),
                )
            )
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
        generation=dict(total=total, completed=done, failed=len(attempts) - done),
        evaluation=dict(completed=scored, total=total),
        usage=dict(
            tokens=sum(a["tokens"] for a in attempts),
            search_tokens=sum(a["search_tokens"] for a in attempts),
            cost_rub=round(cost * data.get("rub_per_usd", RUB_PER_USD), 5),
        ),
    )
    from harness.evaluation.inference import audit_routes

    routes = audit_routes({**data, "task_results": list(pairs.values())})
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
