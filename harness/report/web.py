"""Числовая проекция для сборки Astro. Только stdlib, без раннеров и сетевых вызовов."""

import hashlib
import json
import math
import sys
from collections import defaultdict

from harness import PRISM
from harness.evaluation.results import latest_auto
from harness.experiments.paths import generation_path
from harness.generate.catalog import CatalogIndex, compile_catalog
from harness.report.usage import published_usage
from harness.score.acceptance import accepted
from harness.stats.leaderboard import (
    AXES,
    combined_summaries,
    display_score,
    model_ranks,
    model_summaries,
    stability,
    summarize_runs,
)


def legacy_tables(directory, release, *, catalog=None):
    """Связать оценки и исходные генерации по experiment_id, как в CLI."""
    tables = {}
    results = []
    for category in ("A", "B"):
        path = latest_auto(directory, category, release, release)
        if path is None:
            raise ValueError(f"Нет оценок для {release}, категория {category}")
        result = json.loads(path.read_text(encoding="utf-8"))
        exp = result["experiment_id"]
        if (
            path.name != f"{exp}_auto_l1.json"
            or (result.get("audit") or {}).get("split", "open") != "open"
        ):
            raise ValueError(f"Некорректный источник открытых оценок: {path.name}")
        ids = defaultdict(set)
        for t in result["tasks"]:
            ids[t.get("model_name") or t["model_id"]].add(t["task_id"])
        rows = model_summaries(result)
        ranks = model_ranks(rows)
        summary = {
            name: dict(
                **{a: display_score(v, 2 if a == "Q" else 1) for a, v in row["scores"].items()},
                rank=ranks.get(name),
                taskCount=len(ids[name]),
                attempts=row["attempts"],
                coverage=row["coverage"],
                axesDone=row["axes_done"],
                axesTotal=row["axes_total"],
                oN=row["measured"]["O"],
                solved=row["rate"],
            )
            for name, row in rows.items()
        }
        tables[category] = dict(
            exp=exp,
            generation=generation_path(directory.parent, release, exp)
            .relative_to(directory.parent)
            .as_posix(),
            auto=path.relative_to(directory).as_posix(),
            summary=summary,
        )
        results.append(result)
    if catalog is not None:
        catalog.check_publication(
            (t.get("model_name") or t["model_id"], t["model_id"])
            for result in results
            for t in result["tasks"]
        )
    overall = combined_summaries(results)
    tables["ranks"] = model_ranks(overall)
    tables["overall"] = {
        name: display_score(row["scores"]["Q"], 2) for name, row in overall.items()
    }
    return tables


def cell_stats(groups):
    runs = [r for g in groups for r in g["runs"]]
    row = summarize_runs(runs)
    return dict(
        **row["scores"],
        passed=row["solved"],
        rate=row["rate"],
        spread=stability(groups)["spread"],
    )


def pilot_tables(snapshot, metadata, open_ids, *, without_o=()):
    """Из обезличенной матрицы берём все попытки. В индекс задач попадают только открытые ID."""
    models = []
    summaries = {}
    index = {tid: {} for tid in open_ids}
    by_task = {tid: {} for tid in open_ids}
    cells = {}
    for model in metadata:
        slug = model["slug"]
        tasks = snapshot[slug]
        # В историческом снимке есть только баллы. O=None само по себе
        # не отличает пропуск замера от неприменимости по условию задачи.
        applicable = dict.fromkeys(AXES, 0)
        runs = []
        for task in tasks:
            for run in task["runs"]:
                axes = [a for a in AXES if a != "O" or task["id"] not in without_o]
                if "O" not in axes and run["scores"].get("O") is not None:
                    raise ValueError(f"{slug}: измерена неприменимая ось O")
                for axis in axes:
                    applicable[axis] += 1
                coverage = dict(
                    measured=sum(run["scores"].get(a) is not None for a in axes if a != "Q"),
                    applicable=len(axes) - 1,
                )
                runs.append(dict(scores=run["scores"], detail={"coverage": coverage}))
        row = summarize_runs(runs)
        summaries[slug] = row
        outcomes = model["outcomes"]
        if outcomes.get("solved", 0) != row["solved"] or sum(outcomes.values()) != len(runs):
            raise ValueError(f"Исходы расходятся с оценками: {slug}")
        scores = [display_score(row["scores"][a], 2) for a in AXES]
        models.append(
            dict(
                model,
                **stability(tasks),
                scores=scores,
                passed=row["solved"],
                axesDone=row["axes_done"],
                axesTotal=row["axes_total"],
                applicable=[applicable[a] for a in AXES],
                coverage=[row["measured"][a] for a in AXES],
                attempts=len(runs),
            )
        )
        cells[slug] = []
        for t in tasks:
            cell = cell_stats([t])
            cells[slug].append(cell)
            if t["id"] in index:
                index[t["id"]][slug] = t
                by_task[t["id"]][slug] = cell
    catalog = {
        tid: cell_stats(list(group.values())) | {"models": by_task[tid]}
        for tid, group in index.items()
    }
    ranks = model_ranks(summaries)
    for model in models:
        model["rank"] = ranks.get(model["slug"])
    return dict(models=models, cells=cells, catalog=catalog)


def community_row(entry, root):
    """Только проверенные пары файлов. В браузер передаём агрегаты."""

    def read(suffix, digest):
        path = (root / (entry["path"] + suffix)).resolve()
        if not path.is_relative_to(root.resolve()):
            raise ValueError("Недопустимый путь Community")
        raw = path.read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("Изменился проверенный пакет Community")
        return json.loads(raw)

    experiment = read(".json", entry["generation_sha256"])
    result = read("_submission.json", entry["submission_sha256"])["result"]
    if experiment["experiment_name"] != result["experiment_id"] or any(
        item["release"] != entry["release"] or item["audit"]["split"] != "open"
        for item in (experiment, result)
    ):
        raise ValueError("Для Community требуется открытый прогон того же выпуска")
    if {t["route"]["model"] for t in experiment["task_results"]} != {entry["model"]}:
        raise ValueError("Модель Community не совпадает с маршрутом")
    (model_id,) = result["comparison"]
    tasks = result["tasks"]
    ids = sorted(t["task_id"] for t in tasks)
    if (
        not tasks
        or len(set(ids)) != len(ids)
        or any(
            t["model_id"] != model_id or [r["run_index"] for r in t["runs"]] != [0, 1]
            for t in tasks
        )
    ):
        raise ValueError("Ожидаются две попытки одной модели на каждой задаче")
    runs = [r for t in tasks for r in t["runs"]]
    summary = summarize_runs(runs)
    summary["scores"]["Q"] = math.fsum(r["scores"]["Q"] or 0 for r in runs) / len(runs)
    counts = result["comparison"][model_id]
    if (counts["runs"], counts["solved"], counts["measured"], counts["applicable"]) != (
        len(runs),
        summary["solved"],
        summary["axes_done"],
        summary["axes_total"],
    ):
        raise ValueError("Сводка Community расходится с оценками")
    passed = sum(accepted(r, min_o=result["audit"]["accepted_min_o"]) for r in runs)
    if passed != counts["accepted"]:
        raise ValueError("Число принятых попыток Community не совпадает")
    stats = stability(tasks)
    return {
        **{k: entry[k] for k in ("release", "model", "provider", "source")},
        **summary,
        "accepted": passed,
        "tasks": ids,
        "date": experiment["timestamp"][:10],
        "pairs": stats["pairs"],
        "spread": stats["spread"],
    }


def main():
    data = json.load(sys.stdin)
    entries = compile_catalog(**data["catalog"])
    catalog = CatalogIndex(entries)
    tables = legacy_tables(PRISM / "results/auto", data["legacy"], catalog=catalog)
    tables["usage"] = published_usage(data["legacy"])
    tables["entries"] = entries
    tables["community"] = [
        community_row(entry, PRISM / "results/submissions") for entry in data.get("community", [])
    ]
    json.dump(tables, sys.stdout, ensure_ascii=False, allow_nan=False)


if __name__ == "__main__":
    main()
