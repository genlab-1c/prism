"""Сохранение оценок и дозапись результатов выборочной проверки."""

import json
import os
from contextlib import contextmanager
from pathlib import Path

from harness import PRISM
from harness.bank import holdout, releases
from harness.evaluation.protocol import summarize
from harness.evaluation.results import auto_path, record_release
from harness.experiments.paths import local
from harness.experiments.revisions import preserve
from harness.utils.json_io import write_json_atomic


@contextmanager
def _write_lock(directory):
    """На POSIX сериализуем чтение и замену. Сам JSON при замене меняет inode."""
    if os.name != "posix":
        yield
        return
    import fcntl

    fd = os.open(directory, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _environment(previous, current):
    """Пакет одних отказов не запускал платформу и не меняет её снимок."""
    old, new = (v.get("execution_environment") for v in (previous, current))
    if old == new:
        return old
    for batch, other in ((previous, current), (current, previous)):
        env = other.get("execution_environment") or {}
        if (
            env.get("profile")
            and batch.get("execution_environment") == {"profile": env["profile"]}
            and all(
                r.get("outcome") in ("refused", "token_limit")
                and all(v is None for v in r["scores"].values())
                for g in batch["tasks"]
                for r in g["runs"]
            )
        ):
            return env
    raise ValueError("Несовместимые оценки (execution_environment). Выберите новый --out")


def _check_compatible(previous, current, *, partial):
    legacy = releases.defaults().legacy_release
    if record_release(previous, legacy) != record_release(current, legacy):
        raise ValueError("Разные выпуски банка. Выберите новый --out")
    if previous.get("experiment_id") != current["experiment_id"]:
        raise ValueError("Другой эксперимент. Выберите новый --out")
    if (previous.get("audit") or {}).get("split", "open") != holdout.current():
        raise ValueError("Другой раздел банка. Выберите новый --out")
    # Полный пересчёт может менять методику, так как старые оценки не подмешиваются.
    if not partial:
        return
    if previous.get("scorer", "atomic") != current.get("scorer", "atomic"):
        raise ValueError("Несовместимые оценки (scorer). Выберите новый --out")
    if previous.get("smop_profile", "atomic") != current.get("smop_profile", "atomic"):
        raise ValueError("Несовместимые оценки (smop_profile). Выберите новый --out")
    for field in (
        "protocol_version",
        "constitution_version",
        "edition",
        "evaluator_id",
        "runner",
        "syntax_analyzer",
        "prompt_profile",
        "leaderboard_view",
    ):
        if previous.get(field) != current.get(field):
            raise ValueError(f"Несовместимые оценки ({field}). Выберите новый --out")
    if (previous.get("audit") or {}) != (current.get("audit") or {}):
        raise ValueError("Не совпадают снимки условий оценки. Выберите новый --out")


def result_groups(tasks):
    groups = {}
    for group in tasks:
        key = group["task_id"], group["model_id"]
        indices = [r["run_index"] for r in group["runs"]]
        if key in groups or not indices or len(set(indices)) != len(indices):
            raise ValueError(f"Пустая или повторная группа либо дубликат попытки {key}")
        groups[key] = group
    return groups


def _check_attempts(groups, incoming, *, partial):
    """Пересчёт меняет оценки, но сохраняет идентичность уже полученных ответов."""
    if not partial and groups.keys() - incoming.keys():
        raise ValueError("Пересчёт потеряет группы решений. Выберите новый --out")
    for key in groups.keys() & incoming.keys():
        if groups[key].get("route") != incoming[key].get("route"):
            raise ValueError(f"Изменился маршрут для {key}. Выберите новый --out")
        new = {run["run_index"]: run for run in incoming[key]["runs"]}
        for run in groups[key]["runs"]:
            index = run["run_index"]
            if index not in new:
                raise ValueError(
                    f"Пересчёт потеряет попытку {index} для {key}. Выберите новый --out"
                )
            # Для архивных попыток без хеша возможна только проверка номера.
            if run.get("outcome") and run["outcome"] != new[index].get("outcome"):
                raise ValueError(f"Изменился исход испытания для {key}. Выберите новый --out")
            if run.get("response_hash") and run["response_hash"] != new[index].get("response_hash"):
                raise ValueError(
                    f"Изменился ответ для {key}, попытка {index}. Выберите новый --out"
                )
            if run.get("trial_sha256") and run["trial_sha256"] != new[index].get("trial_sha256"):
                raise ValueError(
                    f"Изменилась запись испытания {index} для {key}. Выберите новый --out"
                )


def save_result(result, out_path=None, *, model_names=None, task_id_set=None, import_only=False):
    """Вернуть путь и число сохранённых старых групп при дозаписи."""
    previous_count = None
    partial = model_names is not None or task_id_set is not None
    if not result["tasks"] and not partial:
        raise ValueError("Нет попыток для сохранения")
    if partial and not result["tasks"]:
        # Иначе дозапись ниже молча сохранит ВСЁ прежнее и отчитается об успехе.
        raise ValueError(
            "фильтр не совпал ни с одной парой эксперимента — проверьте --models / --task"
        )

    if (result.get("audit") or {}).get("split", "open") != holdout.current():
        raise ValueError("Раздел оценки не совпадает с --split")
    previous_path = out_path
    if out_path and out_path.name == "evaluation.json" and len(out_path.parent.name) == 64:
        raise ValueError("Путь указывает на неизменяемую редакцию оценки")
    if out_path is None:
        directory = holdout.storage(PRISM) / "results" / "auto"
        release = record_release(result, releases.defaults().legacy_release)
        out_path = auto_path(directory, release, result["experiment_id"])
        previous_path = directory / out_path.name
    if holdout.current() != "open":
        holdout.inside(holdout.storage(PRISM) / "results", out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    incoming = result_groups(result["tasks"])
    with _write_lock(out_path.parent):
        if import_only:
            # Приём чужого пакета не должен заменять локальные результаты, в том числе архивные.
            for path in (out_path, previous_path):
                if path.exists():
                    if json.loads(path.read_text(encoding="utf-8")) == result:
                        return path, None
                    raise ValueError(f"Уже существует другая оценка: {path.name}")
        merged = result.copy()
        # При первой дозаписи читаем прежний плоский файл. Пишем только в новый.
        if not partial or out_path.exists():
            previous_path = out_path
        previous = None
        if previous_path.exists():
            if holdout.current() != "open":
                holdout.inside(holdout.storage(PRISM) / "results", previous_path)
            previous = json.loads(previous_path.read_text(encoding="utf-8"))
            _check_compatible(previous, result, partial=partial)
            groups = result_groups(previous["tasks"])
            _check_attempts(groups, incoming, partial=partial)
            if partial:
                if environment := _environment(previous, result):
                    merged["execution_environment"] = environment
                previous_count = len(groups.keys() - incoming.keys())
                merged["tasks"] = list((groups | incoming).values())
        if merged.get("audit"):
            merged["comparison"] = summarize(
                merged["tasks"], min_o=merged["audit"]["accepted_min_o"]
            )
        # Дозапись новых пар не плодит полные копии промежуточного отчёта.
        # Перед заменой уже оценённой пары сохраняем исходную редакцию.
        if previous and previous != merged and (not partial or groups.keys() & incoming.keys()):
            preserve(revisions(out_path), previous, "evaluation.json")
        archive = revisions(out_path)
        if not partial and (previous or archive == out_path.parent):
            preserve(archive, merged, "evaluation.json")
        write_json_atomic(out_path, merged)
        result.update(merged)

    return out_path, previous_count


def revisions(path):
    if path.parent.name == "scores" and path.parent.parent.parent.parent.name == "runs":
        return path.parent
    return local(path.parent, Path(".revisions") / path.name)
