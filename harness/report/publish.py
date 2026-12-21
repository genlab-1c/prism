"""Публичный экспорт. Сводные показатели и проверенные обозначения маршрута."""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from datetime import date
from pathlib import Path

from harness import PRISM
from harness.bank import holdout, releases
from harness.bank.tasks import load_tasks
from harness.evaluation.inference import require_verified_routes
from harness.evaluation.load_failure import confirmed_load_failure
from harness.evaluation.protocol import snapshot
from harness.evaluation.validation import (
    check_scores,
    check_versions,
    infra_failed,
    missing_measurements,
    profile_issues,
)
from harness.experiments.endpoint_catalog import public_entry
from harness.experiments.paths import generation_path, is_run, local
from harness.experiments.revisions import check_manifest
from harness.experiments.revisions import digest as record_digest
from harness.generate.adapters.registry import REASONING_EFFORTS
from harness.generate.config import load_generation
from harness.generate.hashing import compute_hash
from harness.report.model_stats import model_stats
from harness.report.open_details import open_details
from harness.report.publications import admit
from harness.schemas.environment import EnvironmentProfile
from harness.schemas.inference import reported_quantization
from harness.score.acceptance import accepted, solved
from harness.score.metrics import evaluation_for
from harness.score.optimization import o_correctness_gate
from harness.score.quality import coverage
from harness.stats.leaderboard import AXES, display_score, model_ranks, stability, summarize_runs


def _check_environment(result, manifest, tasks):
    """Сверяем сохранённые факты без обращения к Docker на машине публикации."""
    profile = manifest["evaluation"]["environment_profile"]
    actual = result.get("execution_environment")
    if not isinstance(actual, dict) or actual.get("profile") != profile:
        raise ValueError("Профиль окружения оценки не соответствует выпуску")
    if not any(
        tasks[group["task_id"]].category == "B" and run["scores"]["Q"] is not None
        for group in result["tasks"]
        for run in group["runs"]
    ):
        return
    expected = releases.read_contract(
        PRISM, Path("environments") / f"{profile}.yaml", EnvironmentProfile
    )
    platform = expected.platform
    build = actual.get("build")
    if (
        expected.id != profile
        or actual.get("platform_version") != platform.version
        or not isinstance(build, str)
        or not build.startswith(platform.version + ".")
        or (platform.build and build != platform.build)
        or not re.fullmatch(r"sha256:[0-9a-f]{64}", str(actual.get("image_id")))
    ):
        raise ValueError("Не подтверждены сборка или образ 1С для выпуска")


def _cost(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError("Недопустимая стоимость")
    return value


def _cost_summary(pairs):
    """Не складываем локальный расчёт и списания API за те же запросы."""
    estimate = round(math.fsum(_cost(p["total_cost"]) for p in pairs), 12)
    logs = [r.get("api_requests") for p in pairs for r in p["runs"]]
    complete = (
        bool(logs)
        and all(logs)
        and all(c.get("cost_usd") is not None for calls in logs for c in calls)
    )
    if complete:
        actual = math.fsum(_cost(c["cost_usd"]) for calls in logs for c in calls)
        return {"cost_usd": round(actual, 12), "cost_source": "api", "estimated_cost_usd": estimate}
    return {"cost_usd": estimate, "cost_source": "estimate"}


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


def _verified_runs(pair, scored, n, task, const, gate, confirmed):
    if (pair.get("route") or {}) != (scored.get("route") or {}):
        raise ValueError("Маршрут оценки не соответствует генерации")
    answers = _attempts(pair, n)
    runs = _attempts(scored, n)
    for i, run in runs.items():
        answer = answers[i]
        if "trial_sha256" in run and run["trial_sha256"] != record_digest(answer):
            raise ValueError("Оценка относится к другому испытанию")
        outcome = answer.get("outcome")
        if outcome != run.get("outcome") or outcome not in (
            None,
            "solution",
            "refused",
            "token_limit",
        ):
            raise ValueError("Исход испытания не подтверждён")
        if outcome in ("refused", "token_limit"):
            if (
                answer.get("success") is not False
                or not isinstance(answer.get("response"), str)
                or answer["response"].strip()
                or answer.get("response_hash")
                or run.get("response_hash")
                or any(run["scores"].get(axis) is not None for axis in AXES)
                or (
                    outcome == "token_limit"
                    and answer.get("finish_reason") not in ("length", "max_tokens")
                )
            ):
                raise ValueError("Противоречивый исход испытания без решения")
            check_scores(run, task, const)
            continue
        if (
            answer["success"] is not True
            or not isinstance(answer["response"], str)
            or not answer["response"].strip()
            or compute_hash(answer["response"]) != run["response_hash"]
            or answer["response_hash"] != run["response_hash"]
        ):
            raise ValueError("Нет подтверждённого ответа для оценки")
        check_scores(run, task, const)
        scores = run["scores"]
        if (
            infra_failed(run)
            or scores["Q"] is None
            or missing_measurements(run, task.category)
            or (i not in confirmed and profile_issues(run))
            or scores.get("S") is None
            or scores.get("M") is None
            or any(
                (run["detail"].get(a) or {}).get("unmeasured")
                in ("not_requested", "generation_failed")
                for a in "SMP"
            )
            or (not task.optimization_applicable and scores.get("O") is not None)
            or (
                i not in confirmed
                and task.optimization_applicable
                and scores["M"] >= gate
                and scores.get("O") is None
            )
        ):
            raise ValueError("Не все попытки оценены")
    return list(runs.values())


def _preview(groups, answers, timestamp):
    """Только агрегаты банка. Для ΔQ нужны два замера, для решения — два испытания."""
    stats = stability({"runs": runs} for runs in groups)
    successes = Counter(sum(solved(r["scores"]) for r in runs) for runs in groups)

    def numeric(key, *, total=False):
        values = [r.get(key) for r in answers]
        if not values or not all(
            type(v) in (float, int) and math.isfinite(v) and v >= 0 for v in values
        ):
            return None
        if key != "temperature" and not all(type(v) is int for v in values):
            return None
        return sum(values) if total else values[0] if len(set(values)) == 1 else None

    try:
        day = date.fromisoformat(str(timestamp)[:10]).isoformat()
    except ValueError:
        day = None
    return {
        "date": day,
        "temperature": numeric("temperature"),
        "max_tokens": numeric("max_tokens"),
        "search_tokens": numeric("context_tokens_total", total=True),
        "code_tokens": numeric("tokens_total", total=True),
        "spread": display_score(stats["spread"], 4),
        "pairs": stats["pairs"],
        "successes": [successes[i] for i in (2, 1, 0)]
        if all(len(g) == 2 for g in groups)
        else None,
    }


def aggregate(experiment, result, models, sections, tasks, const, *, gate=5, min_o=6, precise=None):
    expected = {(mid, tid) for mid in models for tid in sections["all"]}
    raw = _index(experiment["task_results"], expected)
    scored = _index(result["tasks"], expected)
    image = (result.get("execution_environment") or {}).get("image_id")
    confirmed = {
        key: {
            run["run_index"]
            for run in row["runs"]
            if confirmed_load_failure(run, tasks[key[1]], result.get("release"), image, gate)
        }
        for key, row in scored.items()
    }
    incomplete = sum(
        1
        for key, row in scored.items()
        for run in row["runs"]
        if (run.get("detail", {}).get("O") or {}).get("unmeasured") == "incomplete_profiles"
        and run["run_index"] not in confirmed[key]
        and profile_issues(run)
    )
    if incomplete:
        raise ValueError(
            f"Не все попытки оценены полностью. Неполные нагрузочные профили оси O "
            f"у {incomplete} из {sum(len(row['runs']) for row in scored.values())} попыток. "
            "Проверьте detail.O.profiles в AUTO_L1. Счётчик SMOP показывает число "
            "обработанных попыток."
        )
    rows = {}
    ranking = {}
    for mid, (key, n) in models.items():
        if type(n) is not int or n < 1:
            raise ValueError("Нет плана генераций")
        verified = {
            tid: _verified_runs(
                raw[mid, tid], scored[mid, tid], n, tasks[tid], const, gate, confirmed[mid, tid]
            )
            for tid in sections["all"]
        }
        summary = {}
        for section, ids in sections.items():
            runs = [run for tid in sorted(ids) for run in verified[tid]]
            totals = summarize_runs(runs)
            counts = Counter(run.get("outcome") for run in runs)
            # ADR-0007. Нулевой вклад не превращается в измерение оси или Q.
            task_q = [
                math.fsum(r["scores"]["Q"] or 0 for r in verified[tid]) / n for tid in sorted(ids)
            ]
            totals["scores"]["Q"] = math.fsum(task_q) / len(ids) if ids else None
            axes = [
                coverage(
                    run["scores"],
                    tasks[tid].category,
                    const,
                    optimization_applicable=tasks[tid].optimization_applicable,
                )
                for tid in ids
                for run in verified[tid]
            ]
            done = sum(x for x, _ in axes)
            total = sum(y for _, y in axes)
            if section == "all":
                ranking[mid] = totals
                if precise is not None:
                    precise[key] = totals["scores"]["Q"]
            summary[section] = {
                "tasks": len(ids),
                "attempts": totals["attempts"],
                "solutions": totals["measured"]["Q"],
                "refused": counts["refused"],
                "token_limit": counts["token_limit"],
                "axes_done": done,
                "axes_total": total,
                "coverage": display_score(done / total, 6) if total else None,
                "solved": totals["solved"],
                "accepted": sum(accepted(run, min_o=min_o) for run in runs),
                **_cost_summary([raw[mid, tid] for tid in ids]),
                "scores": {a: display_score(v, 4) for a, v in totals["scores"].items()},
                "measured_tasks": {
                    a: sum(
                        any(r["scores"].get(a) is not None for r in verified[tid]) for tid in ids
                    )
                    for a in AXES
                },
            }
        # В публичном файле только известные уровни и количество попыток.
        efforts = Counter(
            level if (level := run.get("reasoning_effort")) in REASONING_EFFORTS else "unknown"
            for tid in sorted(sections["all"])
            for run in raw[mid, tid]["runs"]
        )
        observations = Counter(
            reported_quantization(call.get("quantization")) or "unknown"
            for tid in sorted(sections["all"])
            for run in raw[mid, tid]["runs"]
            for call in run.get("api_requests") or []
            if call.get("status") == 200
        )
        plan = ((experiment.get("audit") or {}).get("generation_routes") or {}).get(key) or {}
        profile = plan.get("inference_profile") or {}
        rows[mid] = {
            "model": key,
            "reasoning_efforts": dict(efforts),
            "requested_quantization": reported_quantization(profile.get("quantization")),
            "quantization_by_request": dict(observations),
            "analytics": model_stats(
                ((raw[mid, tid]["runs"], verified[tid]) for tid in sorted(verified)),
                (experiment.get("audit") or {}).get("limits") or {},
            ),
            "preview": _preview(
                list(verified.values()),
                [r for tid in verified for r in raw[mid, tid]["runs"]],
                experiment.get("timestamp"),
            ),
            **summary,
        }
    return [rows[mid] for mid in model_ranks(ranking)]


def publish(
    path: Path, dry_run: bool, *, replace_reason: str | None = None, collecting: bool = False
) -> dict:
    with holdout.session("all"):
        base = holdout.storage() / "results"
        if path.parent == Path(".") and not path.is_file():
            from harness.evaluation.results import auto_path
            from harness.experiments import registry

            source = registry.find(path.name)
            if registry.active(registry.parts(source)):
                raise ValueError("Дождитесь завершения эксперимента")
            path = auto_path(base / "auto", registry.read(source)["release"], source.stem)
            if not path.is_file():
                raise ValueError("Нет оценки AUTO_L1. Сначала выполните prism score --split all")
        path = holdout.inside(base, path.resolve())
        if not (path.is_relative_to(base / "auto") or path.is_relative_to(base / "runs")):
            raise ValueError("Ожидается файл оценки полного прогона")
        result = json.loads(path.read_text(encoding="utf-8"))
        exp_id = result["experiment_id"]
        if Path(exp_id).name != exp_id:
            raise ValueError("Некорректный идентификатор эксперимента")
        source = generation_path(base, result["release"], exp_id)
        if path.is_relative_to(base / "runs") and not path.is_relative_to(source.parent / "scores"):
            raise ValueError("Чужой каталог оценок")
        experiment = json.loads(source.read_text(encoding="utf-8"))
        check_manifest(source, experiment)
        if is_run(source):
            if result.get("prompt_profile") != experiment["prompt_profile"]:
                raise ValueError("Профиль оценки не соответствует генерации")
            if any(not r.get("trial_sha256") for g in result["tasks"] for r in g["runs"]):
                raise ValueError("Нет отпечатка испытания. Повторите оценку исходных ответов")
            if path.name == "evaluation.json" and path.parent.name != record_digest(result):
                raise ValueError("Повреждена редакция оценки")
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
        if collecting and (
            data["status"] != "collecting"
            or len(opened) != len(data["tasks"])
            or len(full - opened) != data["holdout"]["count"]
        ):
            raise ValueError("Для --collecting нужен актуальный состав наполняемого банка")
        if (
            not collecting
            and not dry_run
            and (
                not digest
                or len(opened) != data["open_target"]
                or len(full - opened) != data["holdout"]["target"]
            )
        ):
            raise ValueError("Для экспорта сначала зафиксируйте полный выпуск через holdout freeze")
        const, proto = evaluation_for(release, PRISM)
        check_versions(result, const, proto)
        current = snapshot(tasks, release, protocol=proto)
        for record in (result, experiment):
            if any(record["audit"].get(k) != v for k, v in current.items()):
                raise ValueError("Состав или версия протокола не совпадает с текущей")
        config = load_generation()
        catalog = config.models
        plan = experiment["audit"]["planned_runs"]
        models = {}
        for key, n in plan.items():
            if key == "mock" and dry_run and not collecting:
                mid = "mock/echo"
            elif key in catalog:
                mid = catalog[key].id
            else:
                raise ValueError("Модель отсутствует в каталоге выпуска")
            models[mid] = (key, n)
        if not models or len(models) != len(plan) or experiment["audit"].get("missing"):
            raise ValueError("Проверьте план и полноту эксперимента")
        if (collecting or not dry_run) and any(type(n) is not int or n != 2 for n in plan.values()):
            raise ValueError("Для Core нужны два испытания на задачу")
        if collecting or not dry_run:
            if experiment["audit"].get("distractors"):
                raise ValueError("Дополнительные объекты не входят в условия Core")
            if any(
                run.get("context_stop") == "no_tools" or not run.get("outcome")
                for pair in experiment["task_results"]
                for run in pair["runs"]
            ):
                raise ValueError("Не подтверждены поиск или исход испытания Core")
        require_verified_routes(
            experiment,
            catalog,
            core_context=releases.context_profile(PRISM, data["generation"]),
            model_params=config.profiles[release]["model_params"],
        )
        precise = {}
        sections = {"open": opened, "holdout": full - opened, "all": full}
        payload = {
            "release": release,
            "smop_profile": const.profile,
            "scorer": proto.scorer,
            "constitution_version": const.version,
            "protocol_version": proto.version,
            "sha256": digest,
            "integrity": data.get("integrity"),
            "models": aggregate(
                experiment,
                result,
                models,
                sections,
                by_id,
                const,
                gate=o_correctness_gate(proto),
                min_o=proto.acceptance.min_o,
                precise=precise,
            ),
        }
        if any(key != "mock" for key in plan):
            _check_environment(result, data, by_id)
        # Только ключи каталога и проверенный slug из плана. Не копируем поля ответа API.
        for row in payload["models"]:
            key = row["model"]
            if key == "mock":
                continue
            entry = catalog[key]
            route = experiment["audit"]["generation_routes"][key]
            profile = route.get("inference_profile")
            row.update(public_entry(source.with_suffix(".parts"), key, route))
            row.update(
                model_key=entry.model_key,
                provider=entry.provider,
                inference=profile["endpoint"] if profile else entry.provider,
                inference_status="verified" if profile else "direct",
            )
        if collecting:
            payload["collecting"] = {"open": len(opened), "closed": len(full - opened)}
        details = {}
        if (collecting or not dry_run) and opened:
            details = open_details(experiment, result, models, opened, proto.acceptance.min_o)
            for row in payload["models"]:
                row["open_details"] = details[row["model"]][0]
        if dry_run:
            return payload
        return admit(
            local(PRISM, Path("results")),
            base,
            payload,
            experiment,
            result,
            precise,
            reason=replace_reason,
            details=details,
        )
