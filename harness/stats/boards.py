"""Чтение сохранённых рейтингов открытых выпусков."""

import json
from dataclasses import dataclass
from pathlib import Path

from harness import PRISM
from harness.bank import holdout, releases
from harness.evaluation.orchestrate import newest_autos, release_of
from harness.report.publications import read_public
from harness.stats.leaderboard import ranked_models


@dataclass
class Board:
    name: str
    tasks: int
    ranking: list
    pilot: bool = False
    path: Path | None = None
    record: dict | None = None
    publication: dict | None = None

    @property
    def info(self):
        return f"Задач {self.tasks}  ·  Моделей {len(self.ranking)}"


def _saved(name, groups):
    return Board(name, len({g["task_id"] for g in groups}), ranked_models({"tasks": groups}))


def _pilot(path: Path, release):
    data = json.loads(path.read_text(encoding="utf-8"))
    if data["release"] != release["id"]:
        raise ValueError("Сводка пилота не соответствует выпуску")
    rows = []
    for item in data["models"]:
        values = dict(zip("SMOPQ", item["scores"], strict=True))
        values["cov"] = item["axes_done"] / item["axes_total"] if item["axes_total"] else None
        rows.append((item["name"], values, item["attempts"]))
    return Board(release["title"] + " · Пилот", data["task_count"], rows, True)


def _record(path, release):
    record = json.loads(path.read_text(encoding="utf-8"))
    holdout.check_record(record)
    if release and release_of(record) != release:
        raise SystemExit(f"оценка не относится к выпуску {release}")
    return record


def boards(selected_release=None, *, experiment=None):
    """Пилот, общая сводка и измерения хранятся и показываются раздельно."""
    if experiment:
        record = _record(experiment, selected_release)
        board = _saved(record["experiment_id"], record["tasks"])
        board.path, board.record = experiment, record
        return [board]
    result = []
    for release in releases.registered():
        key = release["id"]
        if selected_release and key != selected_release:
            continue
        title = release["title"]
        if holdout.current() == "open" and release["status"] != "draft":
            public = read_public(PRISM / "results", key)
            if public:
                ranking = []
                for item in public["models"]:
                    row = item["all"]
                    metrics = {**row["scores"], "cov": row.get("coverage")}
                    ranking.append((item["model"], metrics, row["attempts"]))
                result.append(
                    Board(
                        title + " · Официальный рейтинг", row["tasks"], ranking, publication=public
                    )
                )
                continue
            if key != releases.defaults().legacy_release:
                continue
        pilot = PRISM / "results" / "auto" / key / "pilot_summary.json"
        if holdout.current() == "open" and release["status"] == "draft" and pilot.is_file():
            result.append(_pilot(pilot, release))
        categories = []
        for path in newest_autos(release=key):
            record = _record(path, key)
            categories.append((path, record))
        if len(categories) > 1:
            result.append(
                _saved(title + " · Сводка", [g for _, r in categories for g in r["tasks"]])
            )
        for path, record in categories:
            cat = path.name.split("_")[1]
            label = (
                {"A": "Алгоритмы", "B": "Платформа 1С"}.get(cat, cat)
                if len(categories) > 1
                else "Оценка L1"
            )
            board = _saved(f"{title} · {label}", record["tasks"])
            board.path, board.record = path, record
            result.append(board)
    return result
