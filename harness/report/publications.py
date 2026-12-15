"""Принятые оценки полного банка. Единственная точка переключения — публичный JSON."""

import json
from pathlib import Path

from harness.evaluation.store import _write_lock
from harness.experiments.paths import identifier, local
from harness.experiments.revisions import digest, preserve
from harness.utils.json_io import write_json_atomic


def read_public(root: Path, release: str):
    path = local(root, Path("public") / f"{identifier(release)}.json")
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if data["release"] != release or not data["models"]:
        raise ValueError("Неверная сводка выпуска")
    return data


def admit(root, private, payload, experiment, evaluation, precise, *, reason=None):
    """Добавить результаты одной публикации, сохранив ссылки на прежнюю редакцию."""
    release = identifier(payload["release"])
    out = local(root, Path("public") / f"{release}.json")
    registry = local(private, Path("registry") / release)
    header = {k: v for k, v in payload.items() if k != "models"}
    source = {
        "experiment_id": experiment["experiment_name"],
        "generation": digest(experiment),
        "evaluation": digest(evaluation),
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    with _write_lock(out.parent):
        old = read_public(root, release)
        entries = {}
        parent = None
        if old:
            parent = old.get("revision")
            if not parent:
                raise ValueError("Старая публикация без реестра требует отдельного импорта")
            path = local(registry, Path(identifier(parent)) / "registry.json")
            prior = json.loads(path.read_text(encoding="utf-8"))
            if digest(prior) != parent or old != {**prior["public"], "revision": parent}:
                raise ValueError("Реестр и публичная сводка расходятся")
            if header != {k: v for k, v in prior["public"].items() if k != "models"}:
                raise ValueError("Изменились состав банка или версии оценки")
            entries = prior["entries"]
        rows = {r["model"]: r for r in old["models"]} if old else {}
        changed = False
        for row in payload["models"]:
            key = row["model"]
            entry = {**source, "q": precise[key]}
            if key in entries:
                if entry == entries[key] and row == rows[key]:
                    continue
                if not (reason or "").strip():
                    raise ValueError(
                        f"{key}: результат уже принят. Для замены укажите --replace-reason"
                    )
            rows[key] = row
            entries[key] = entry
            changed = True
        if not changed:
            return old
        # Сначала пишем закрытые снимки. При обрыве старый указатель остаётся валиден.
        preserve(registry, experiment, "generations.json")
        preserve(registry, evaluation, "evaluation.json")
        order = sorted(entries, key=lambda key: (-entries[key]["q"], key))
        public = {**header, "models": [rows[key] for key in order]}
        version = preserve(
            registry,
            dict(parent=parent, reason=reason, entries=entries, public=public),
            "registry.json",
        )
        result = {**public, "revision": version}
        write_json_atomic(out, result)
        return result
