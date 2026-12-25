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


def release_params(profile, entries, release):
    overrides = profile.get("overrides", {})
    routes = {f"{m['model_key']}@{m['provider']}": key for key, m in entries.items()}
    unknown = set(overrides) - routes.keys()
    if unknown:
        raise ValueError(f"{release}: неизвестные маршруты в профиле генерации: {sorted(unknown)}")
    fields = {"runs", "temperature", "max_tokens"}
    if set(profile) - fields - {"overrides", "retries"}:
        raise ValueError(f"{release}: неизвестные параметры профиля генерации")
    base = {k: profile[k] for k in ("runs", "temperature", "max_tokens")}
    per_model = {key: base | overrides.get(route, {}) for route, key in routes.items()}
    for key, p in per_model.items():
        if (
            set(p) != fields
            or type(p["temperature"]) not in (int, float)
            or any(type(p[k]) is not int or p[k] < 1 for k in ("runs", "max_tokens"))
            or not 0 <= p["temperature"] <= 2
        ):
            raise ValueError(f"Некорректные параметры генерации: {key}")
    return {**base, "retries": profile["retries"], "model_params": per_model}


def load_generation(root: Path = PRISM) -> Generation:
    entries = load_catalog(root)
    from harness.bank import releases
    from harness.schemas.releases import GenerationParams

    profiles = {}
    for manifest in releases.registered(root):
        release = manifest["id"]
        config = releases.read_profile(
            root, "params", manifest["generation"]["params"], GenerationParams
        )
        settings = config.model_dump(exclude={"id", "version"})
        profiles[release] = release_params(settings, entries, release)
    default = releases.defaults(root).default_release
    common = profiles[default]
    return Generation(
        models=entries,
        params=profiles[default],
        profiles=profiles,
        common=common,
        prompts=load_conditions(default, root).system,
    )
