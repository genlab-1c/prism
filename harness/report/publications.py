"""Принятые оценки полного банка. Единственная точка переключения — публичный JSON."""

import hashlib
import json
from pathlib import Path

from harness.evaluation.store import _write_lock
from harness.experiments.paths import identifier, local
from harness.experiments.revisions import digest, preserve
from harness.utils.json_io import atomic_output, write_json_atomic


def read_public(root: Path, release: str):
    path = local(root, Path("public") / f"{identifier(release)}.json")
    return _read_summary(path, release)


def _read_summary(path, release):
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if data["release"] != release or not data["models"]:
        raise ValueError("Неверная сводка выпуска")
    return data


def _check_sources(registry, entries, incoming, replaced):
    """Новая редакция не должна ссылаться на утерянные или повреждённые исходники."""
    checked = set()
    retained = {entry["generation"] for model, entry in entries.items() if model not in replaced}
    for entry in entries.values():
        for field, filename in (
            ("generation", "generations.json"),
            ("evaluation", "evaluation.json"),
        ):
            key = identifier(entry[field])
            path = local(registry, Path(key) / filename)
            if path in checked:
                continue
            record = json.loads(path.read_bytes()) if path.is_file() else None
            if record is None or digest(record) != key:
                raise ValueError(f"Повреждён источник публикации: {filename}")
            if field == "generation" and key in retained:
                prior = record.get("audit") or {}
                if any(
                    prior.get(k) != incoming.get(k) for k in ("generation", "scoring", "packages")
                ):
                    raise ValueError("Разные условия генерации или оценки в одном рейтинге")
            checked.add(path)


def admit(root, private, payload, experiment, evaluation, precise, *, reason=None, details=None):
    """Добавить результаты одной публикации, сохранив ссылки на прежнюю редакцию."""
    release = identifier(payload["release"])
    if "collecting" in payload:
        counts = payload["collecting"]
        size = identifier(f"{counts['open']}-{counts['closed']}")
        # При добавлении задач новая сводка начинается отдельно от предыдущей.
        scope = Path("collecting") / release
        out = local(root, scope / f"{size}.json")
        registry = local(private, Path("registry") / scope / size)
    else:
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
        old = _read_summary(out, release)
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
            _check_sources(
                registry,
                entries,
                experiment.get("audit") or {},
                {r["model"] for r in payload["models"]},
            )
        rows = {r["model"]: r for r in old["models"]} if old else {}
        changed = False
        for row in payload["models"]:
            key = row["model"]
            entry = {**source, "q": precise[key]}
            if row.get("model_key"):
                for existing in rows.values():
                    if existing.get("model_key") == row["model_key"] and any(
                        existing.get(k) != row.get(k) for k in ("model", "provider", "inference")
                    ):
                        raise ValueError(
                            "Другой маршрут той же модели требует отдельного решения о публикации"
                        )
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
        # Карточки неизменяемы. До смены указателя проверяем и сохранённые модели.
        for key, row in rows.items():
            checksum = row.get("open_details")
            if not checksum:
                continue
            path = local(root, Path("details") / release / (identifier(checksum) + ".json"))
            if path.exists():
                if hashlib.sha256(path.read_bytes()).hexdigest() != checksum:
                    raise ValueError("Повреждены данные карточки модели")
            else:
                content = (details or {}).get(key)
                if not content or hashlib.sha256(content[1]).hexdigest() != checksum:
                    raise ValueError("Отсутствуют данные карточки модели")
                path.parent.mkdir(parents=True, exist_ok=True)
                with atomic_output(path) as tmp:
                    tmp.write_bytes(content[1])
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
