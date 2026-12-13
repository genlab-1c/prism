"""Каналы доступа, модели, параметры генерации и издания."""

from pathlib import Path

from harness import PRISM
from harness.bank.conditions import load_conditions
from harness.generate.catalog import CatalogIndex, compile_catalog
from harness.schemas.generation import Edition, Generation
from harness.utils.yaml import read_yaml


def load_edition(name: str, root: Path = PRISM) -> Edition:
    return Edition(**read_yaml(root / "editions" / f"{name}.yaml"))


def load_catalog(root: Path = PRISM):
    catalog = compile_catalog(
        **{
            key: read_yaml(root / "generation" / f"{key}.yaml")[key]
            for key in ("models", "providers", "routes")
        }
    )
    from harness.generate.adapters.registry import ADAPTER_REQUIRED_KEYS

    for key, entry in catalog.items():
        adapter = entry["access"]["adapter"]
        if adapter not in ADAPTER_REQUIRED_KEYS:
            raise ValueError(f"{key}: неизвестный адаптер {adapter}")
    CatalogIndex(catalog)
    return catalog


def release_params(data, entries, release):
    profile = data["releases"].get(release, {})
    common = data["defaults"] | profile
    overrides = common.pop("overrides", {})
    routes = {f"{m['model_key']}@{m['provider']}": key for key, m in entries.items()}
    unknown = set(overrides) - routes.keys()
    if unknown:
        raise ValueError(f"Неизвестные маршруты в params.yaml: {sorted(unknown)}")
    fields = {"runs", "temperature", "max_tokens"}
    if set(profile) - fields - {"overrides"}:
        raise ValueError(f"{release}: неизвестные параметры выпуска в params.yaml")
    base = {k: common[k] for k in ("runs", "temperature", "max_tokens")}
    per_model = {key: base | overrides.get(route, {}) for route, key in routes.items()}
    for key, p in per_model.items():
        if (
            set(p) != fields
            or type(p["temperature"]) not in (int, float)
            or any(type(p[k]) is not int or p[k] < 1 for k in ("runs", "max_tokens"))
            or not 0 <= p["temperature"] <= 2
        ):
            raise ValueError(f"Некорректные параметры генерации: {key}")
    return {**common, "model_params": per_model}


def load_generation(root: Path = PRISM) -> Generation:
    entries = load_catalog(root)
    data = read_yaml(root / "generation" / "params.yaml")
    profiles = {release: release_params(data, entries, release) for release in data["releases"]}
    from harness.bank.releases import defaults

    default = defaults(root).default_release
    common = release_params(data, entries, None)
    return Generation(
        models=entries,
        params=profiles.get(default, common),
        profiles=profiles,
        common=common,
        prompts=load_conditions(default, root).system,
    )
