"""Подбор связанных файлов для аудита и сопоставление попыток с оценками."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from harness import PRISM
from harness.bank import holdout, releases
from harness.evaluation import results
from harness.evaluation.inference import audit_routes
from harness.utils.bsl import extract_code


def _read(path: Path, field: str) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get(field), list):
        raise ValueError(f"{path.name}: отсутствует список {field}")
    holdout.check_record(data)
    return data


def load_corpus(
    category: str | None,
    experiment: Path | None = None,
    auto: Path | None = None,
    *,
    release: str | None = None,
) -> dict:
    """Для указанного файла найти вторую часть пары по ID эксперимента."""
    root = holdout.storage(PRISM) / "results"
    legacy = releases.defaults().legacy_release
    if not experiment and not auto:
        raise ValueError("Укажите файл генераций или оценок")
    if experiment:
        exp = _read(experiment, "task_results")
        name = exp.get("experiment_name")
        if not isinstance(name, str) or not name:
            raise ValueError("В генерациях нет experiment_name")
        release = release or results.record_release(exp, legacy)
        if not auto:
            target = results.auto_path(root / "auto", release, name)
            flat = root / "auto" / target.name
            auto = flat if not target.exists() and flat.is_file() else target

    au = _read(auto, "tasks")
    name = au.get("experiment_id")
    if not isinstance(name, str) or not name or Path(name).name != name:
        raise ValueError("Некорректный experiment_id в оценках")
    exp_path = experiment or results.generation_path(root, results.record_release(au, legacy), name)
    auto_path = auto
    if not experiment:
        exp = _read(exp_path, "task_results")
    if name != exp.get("experiment_name"):
        raise ValueError("Генерации и оценки относятся к разным экспериментам")
    release = release or results.record_release(exp, legacy)
    if not release or any(results.record_release(r, legacy) != release for r in (exp, au)):
        raise ValueError("Не совпадают выпуски генераций, оценок или --release")
    fixed = releases.manifest(PRISM, release).get("category")
    prefix = name.split("_")[1] if name.startswith(("experiment_A_", "experiment_B_")) else None
    categories = {
        v for v in (category, fixed, prefix, exp.get("category"), au.get("category")) if v
    }
    if len(categories) != 1 or not categories <= {"A", "B"}:
        raise ValueError("Не удалось однозначно определить категорию эксперимента")
    category = categories.pop()
    return _join(exp, au, category, release, exp_path, auto_path)


def _join(
    exp: dict, au: dict, category: str, release: str, exp_path: Path, auto_path: Path
) -> dict:
    """Сопоставить оценки с генерациями, сохранив сведения о дублях и пропусках."""
    name = au["experiment_id"]
    gen: dict[tuple, dict] = {}
    aliases = defaultdict(list)
    gen_ids: dict[str, set[str]] = defaultdict(set)
    for tr in exp["task_results"]:
        gen_ids[tr["model_name"]].add(tr["model_id"])
        for r in tr["runs"]:
            alias = (tr["task_id"], tr["model_name"], r["run_index"])
            key = (*alias, tr["model_id"])
            if key in gen:
                raise ValueError(f"Дубль генерации: {key}")
            aliases[alias].append(key)
            gen[key] = {"tr": tr, "r": r}

    # Одна пара (задача, модель, прогон) может встретиться в оценках дважды: след прошлого
    # скоринга под прежним id канала. Живая запись — та, чей хеш ответа совпадает с рулоном.
    by_key: dict[tuple, list[tuple[dict, dict]]] = defaultdict(list)
    for g in au.get("tasks", []):
        for r in g["runs"]:
            alias = (g["task_id"], g["model_name"], r["run_index"])
            key = (*alias, g.get("model_id"))
            # В архиве канал модели мог сменить id. Имени достаточно только без конкурирующих каналов.
            if key not in gen and len(aliases[alias]) == 1:
                key = aliases[alias][0]
            by_key[key].append((g, r))

    if not gen and not by_key:
        raise ValueError("В файлах нет попыток для аудита")
    records, orphans, dups = [], [], []
    seen = set()
    for key, entries in by_key.items():
        src = gen.get(key)
        if src is None:
            for g, r in entries:
                orphans.append(
                    {
                        "key": key,
                        "model_id": g.get("model_id"),
                        "hash": r.get("response_hash"),
                        "scores": r.get("scores", {}),
                    }
                )
            continue
        if len(entries) > 1:
            live = next(
                (
                    e
                    for e in entries
                    if (e[1].get("response_hash") or "") == (src["r"].get("response_hash") or "")
                ),
                entries[-1],
            )
            for entry in entries:
                if entry is live:
                    continue
                g, r = entry
                dups.append(
                    {
                        "key": key,
                        "model_id": g.get("model_id"),
                        "hash": r.get("response_hash"),
                        "scores": r.get("scores", {}),
                        "detail": r.get("detail", {}),
                    }
                )
            entries = [live]
        for g, r in entries:
            seen.add(key)
            gr = src["r"]
            records.append(
                {
                    "cat": category,
                    "task_id": g["task_id"],
                    "model_name": g["model_name"],
                    "model_id_auto": g.get("model_id"),
                    "model_id_gen": src["tr"]["model_id"],
                    "run_index": r["run_index"],
                    "scores": r.get("scores", {}),
                    "detail": r.get("detail", {}),
                    "hash_auto": r.get("response_hash") or "",
                    "hash_gen": gr.get("response_hash") or "",
                    "response": gr.get("response") or "",
                    "code": extract_code(gr.get("response") or ""),
                    "tokens_output": gr.get("tokens_output", 0),
                    "max_tokens": gr.get("max_tokens", 0),
                    "provenance": gr.get("provenance", ""),
                    "generated_at": gr.get("generated_at", ""),
                    "success": gr.get("success", True),
                    "error": gr.get("error"),
                }
            )

    return {
        "experiment_id": name,
        "inference_audit": audit_routes(exp),
        "image_id": (au.get("execution_environment") or {}).get("image_id"),
        "category": category,
        "records": records,
        "meta": {
            "release": release,
            "smop_profile": au.get("smop_profile", "atomic"),
            "scorer": au.get("scorer", "atomic"),
            **{
                k: au.get(k)
                for k in ("protocol_version", "constitution_version", "edition", "runner")
            },
        },
        "exp_path": Path(exp_path),
        "auto_path": Path(auto_path),
        "orphans": orphans,
        "dups": dups,
        "unscored": sorted(set(gen) - seen),
        "model_ids": {n: sorted(v) for n, v in gen_ids.items()},
    }


def select_corpora(category, experiment, auto, release):
    """Явная пара читается один раз. Иначе выбираем последнюю оценку каждой категории."""
    if experiment or auto:
        return [load_corpus(category, experiment, auto, release=release)]
    config = releases.defaults()
    release = release or config.default_release
    fixed = releases.manifest(PRISM, release).get("category")
    if fixed and category and fixed != category:
        raise ValueError(f"В выпуске {release} нет категории {category}")
    selected = category or fixed
    directory = holdout.storage(PRISM) / "results" / "auto"
    corpora = []
    for cat in [selected] if selected else ["A", "B"]:
        path = results.latest_auto(
            directory, cat, release, config.legacy_release, split=holdout.current()
        )
        if path:
            corpora.append(load_corpus(cat, auto=path, release=release))
    return corpora
