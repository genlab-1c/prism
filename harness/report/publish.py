"""Публичный экспорт. Из закрытого эксперимента выходят только числа и ключи каталога."""

from __future__ import annotations

import json
import math
from pathlib import Path

from harness import PRISM
from harness.bank import holdout, releases
from harness.bank.tasks import load_tasks
from harness.evaluation.protocol import snapshot
from harness.evaluation.validation import check_scores, check_versions, infra_failed
from harness.generate.config import load_generation
from harness.generate.hashing import compute_hash
from harness.score.metrics import evaluation_for
from harness.stats.leaderboard import AXES, display_score, model_ranks, summarize_runs


def _cost(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError("Недопустимая стоимость")
    return value


def _index(rows, expected):
    indexed = {(row["model_id"], row["task_id"]): row for row in rows}
    if set(indexed) != expected or len(indexed) != len(rows):
        raise ValueError("Пропущенные, лишние или повторяющиеся пары модель × задача")
    return indexed


def _attempts(row, n):
    attempts = {r["run_index"]: r for r in row["runs"]}
    if (
        len(row["runs"]) != n
        or any(type(i) is not int for i in attempts)
        or set(attempts) != set(range(n))
    ):
        raise ValueError("Неполный набор попыток")
    return attempts


def _verified_runs(pair, scored, n, task, const):
    answers = _attempts(pair, n)
    runs = _attempts(scored, n)
    for i, run in runs.items():
        answer = answers[i]
        if (
            answer["success"] is not True
            or not isinstance(answer["response"], str)
            or not answer["response"].strip()
            or compute_hash(answer["response"]) != run["response_hash"]
            or answer["response_hash"] != run["response_hash"]
        ):
            raise ValueError("Нет подтверждённого ответа для оценки")
        check_scores(run, task, const)
        if infra_failed(run) or run["scores"]["Q"] is None:
            raise ValueError("Не все попытки оценены")
    return list(runs.values())


def aggregate(experiment, result, models, sections, tasks, const):
    expected = {(mid, tid) for mid in models for tid in sections["all"]}
    raw = _index(experiment["task_results"], expected)
    scored = _index(result["tasks"], expected)
    rows = {}
    ranking = {}
    for mid, (key, n) in models.items():
        if type(n) is not int or n < 1:
            raise ValueError("Нет плана генераций")
        verified = {
            tid: _verified_runs(raw[mid, tid], scored[mid, tid], n, tasks[tid], const)
            for tid in sections["all"]
        }
        summary = {}
        for section, ids in sections.items():
            totals = summarize_runs([run for tid in sorted(ids) for run in verified[tid]])
            if section == "all":
                ranking[mid] = totals
            cost = math.fsum(_cost(raw[mid, tid]["total_cost"]) for tid in ids)
            summary[section] = {
                "tasks": len(ids),
                "attempts": totals["attempts"],
                "solved": totals["solved"],
                "cost_usd": round(cost, 6),
                "scores": {a: display_score(v, 4) for a, v in totals["scores"].items()},
                "measured_tasks": {
                    a: sum(
                        any(r["scores"].get(a) is not None for r in verified[tid]) for tid in ids
                    )
                    for a in AXES
                },
            }
        rows[mid] = {"model": key, **summary}
    return [rows[mid] for mid in model_ranks(ranking)]


def publish(path: Path, dry_run: bool) -> dict:
    with holdout.session("all"):
        base = holdout.storage() / "results"
        holdout.inside(base / "auto", path)
        result = json.loads(path.read_text(encoding="utf-8"))
        exp_id = result["experiment_id"]
        if Path(exp_id).name != exp_id:
            raise ValueError("Некорректный идентификатор эксперимента")
        source = holdout.inside(base, base / f"{exp_id}.json")
        experiment = json.loads(source.read_text(encoding="utf-8"))
        for record in (result, experiment):
            holdout.check_record(record)
        release = result["release"]
        if (
            experiment["release"] != release
            or experiment["experiment_name"] != exp_id
            or result["edition"] != "core"
            or result["evaluator_id"] != "auto_l1"
        ):
            raise ValueError("Оценка не соответствует эксперименту выпуска")
        tasks = load_tasks(release=release)
        opened = {t.id for t in load_tasks(release=release, split="open")}
        by_id = {t.id: t for t in tasks}
        full = set(by_id)
        data = releases.manifest(PRISM, release)
        if not data.get("holdout") or not data["evaluation"]["audit"]:
            raise ValueError("Для экспорта требуются holdout и аудит выпуска")
        digest = (data.get("integrity") or {}).get("holdout_digest")
        if not dry_run and (
            not digest
            or len(opened) != data["open_target"]
            or len(full - opened) != data["holdout"]["target"]
        ):
            raise ValueError("Для экспорта сначала зафиксируйте полный выпуск через holdout freeze")
        const, proto = evaluation_for(release, PRISM)
        check_versions(result, const, proto)
        current = snapshot(tasks, release, protocol=proto)
        for record in (result, experiment):
            if any(record["audit"].get(k) != v for k, v in current.items()):
                raise ValueError("Состав или версия протокола не совпадает с текущей")
        catalog = load_generation().models
        plan = experiment["audit"]["planned_runs"]
        models = {}
        for key, n in plan.items():
            if key == "mock" and dry_run:
                mid = "mock/echo"
            elif key in catalog:
                mid = catalog[key].id
            else:
                raise ValueError("Модель отсутствует в каталоге выпуска")
            models[mid] = (key, n)
        if not models or len(models) != len(plan) or experiment["audit"].get("missing"):
            raise ValueError("Проверьте план и полноту эксперимента")
        sections = {"open": opened, "holdout": full - opened, "all": full}
        payload = {
            "release": release,
            "smop_profile": const.profile,
            "scorer": proto.scorer,
            "constitution_version": const.version,
            "protocol_version": proto.version,
            "sha256": digest,
            "integrity": data.get("integrity"),
            "models": aggregate(experiment, result, models, sections, by_id, const),
        }
        if not dry_run:
            out = holdout.inside(PRISM, PRISM / "results/public" / f"{release}.json")
            out.parent.mkdir(parents=True, exist_ok=True)
            with out.open("x", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2, allow_nan=False)
                f.write("\n")
        return payload
