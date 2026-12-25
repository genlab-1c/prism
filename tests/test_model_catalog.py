import json

import pytest

from harness import PRISM
from harness.cli.app import main
from harness.generate.catalog import CatalogIndex, compile_catalog, resolve_keys
from harness.generate.config import load_generation
from harness.generate.usage.pricing import RUB_PER_USD
from harness.utils.yaml import read_yaml


@pytest.fixture
def catalog():
    return {
        key: read_yaml(PRISM / "generation" / f"{key}.yaml")[key]
        for key in ("models", "providers", "routes")
    }


def test_route_ids_and_publication(catalog):
    routes = catalog["routes"]["glm-5.3-flash"]
    routes["another"] = dict(api_id="glm-5.3-flash", capabilities={})
    catalog["providers"]["another"] = dict(name="Another", adapter="openrouter", hosting="cloud")
    rows = compile_catalog(**catalog)
    new = rows["glm-5.3-flash@another"]
    assert new["id"] != new["api_id"] == rows["glm53_flash"]["api_id"]
    index = CatalogIndex(rows)
    index.check_publication([("GLM 5.3 Flash", "legacy"), ("GLM 5.3 Flash", "glm-5.3-flash")])
    with pytest.raises(ValueError, match="Две строки"):
        index.check_publication([("GLM 5.3 Flash", "glm-5.3-flash"), (new["name"], new["id"])])


def test_local_runtime(catalog):
    catalog["providers"]["local"] = dict(
        name="Local", adapter="openai_compat", hosting="local", endpoint="http://localhost:11434/v1"
    )
    route = dict(api_id="glm-q4", capabilities={})
    catalog["routes"]["glm-5.3-flash"]["local"] = route
    with pytest.raises(ValueError, match="движок"):
        compile_catalog(**catalog)
    route["inference"] = {"engine": "ollama", "quantization": "Q4"}
    entry = compile_catalog(**catalog)["glm-5.3-flash@local"]
    assert entry["hosting"] == "local" and entry["inference"]["quantization"] == "Q4"


def test_provider_required():
    models = load_generation().models
    with pytest.raises(ValueError, match="--provider"):
        resolve_keys(models, ["glm-5.3-flash"])
    assert resolve_keys(models, ["glm-5.3-flash"], "openrouter") == ["glm53_flash_or"]
    assert resolve_keys(models, ["glm53_flash_or"]) == ["glm53_flash_or"]
    with pytest.raises(ValueError):
        resolve_keys(models, ["glm53_flash_or"], "aitunnel")


def test_explicit_route_and_conflicts():
    models = load_generation().models
    address = "glm-5.3-flash@openrouter"
    assert resolve_keys(models, [address]) == ["glm53_flash_or"]
    with pytest.raises(ValueError, match="Повтор"):
        resolve_keys(models, [address, "glm53_flash_or"])
    with pytest.raises(ValueError, match="Нет маршрута"):
        resolve_keys(models, [address], "aitunnel")


def test_catalog_rejects_duplicate_targets(catalog):
    routes = catalog["routes"]
    routes["glm-5.3-flash"]["aitunnel"]["api_id"] = routes["deepseek-v4-flash"]["aitunnel"][
        "api_id"
    ]
    with pytest.raises(ValueError, match="Повтор API ID"):
        compile_catalog(**catalog)


def test_route_records_endpoint_change():
    entry = load_generation().models["glm53_flash"]
    before = entry.route_snapshot()
    entry.access.endpoint = "https://example.org/v1"
    assert before != entry.route_snapshot()
    assert "example.org" not in repr(entry.route_snapshot())


@pytest.mark.parametrize("endpoint", ["https://user:pass@host", "https://host?key=value", "bad"])
def test_invalid_endpoint(catalog, endpoint):
    catalog["providers"]["aitunnel"]["endpoint"] = endpoint
    with pytest.raises(ValueError, match="endpoint"):
        compile_catalog(**catalog)


def test_cli_catalog(capsys):
    assert main(["providers", "--json"]) == 0
    assert "aitunnel" in {r["key"] for r in json.loads(capsys.readouterr().out)["providers"]}
    assert main(["models", "--search", "glm-5.3-flash", "--json"]) == 0
    (row,) = json.loads(capsys.readouterr().out)["models"]
    assert {"aitunnel", "openrouter"} <= {r["provider"] for r in row["routes"]}


@pytest.mark.parametrize("release,cap", [("prism-1.0-0626", 16384), ("prism-1.1-1226", 65536)])
def test_preview_profile(capsys, release, cap):
    assert (
        main(
            [
                "run",
                "--release",
                release,
                "--category",
                "B",
                "--models",
                "claude-opus-5.5",
                "--provider",
                "aitunnel",
                "--max-cost-rub",
                str(RUB_PER_USD),
                "--dry-run",
                "--json",
            ]
        )
        == 0
    )
    data = json.loads(capsys.readouterr().out)
    assert data["routes"][0]["max_tokens"] == cap
    assert data["plan"]["max_cost"] == 1


def test_no_release_leakage():
    profiles = load_generation().profiles
    assert {
        tuple(p[k] for k in ("runs", "temperature", "max_tokens"))
        for p in profiles["prism-1.1-1226"]["model_params"].values()
    } == {(2, 0.1, 65536)}


def test_legacy_rows_are_preserved():
    models = load_generation().models
    assert models["glm53_flash"].name == "GLM 5.3 Flash"
    assert models["glm53_flash_or"].name == "GLM 5.3 Flash (OpenRouter)"


def test_usage_does_not_add_billing_or_reasoning(tmp_path):
    from harness.report.usage import published_usage

    folder = tmp_path / "results"
    (folder / "usage").mkdir(parents=True)
    (folder / "usage" / "test.json").write_text(
        json.dumps(dict(billing={"approx_tokens": 900}, experiments=["exp"]))
    )
    runs = [dict(tokens_input=10, tokens_output=20, tokens_reasoning=19, tokens_cached=5), {}]
    (folder / "exp.json").write_text(json.dumps(dict(task_results=[dict(runs=runs)])))
    report = published_usage("test", tmp_path)
    assert report["saved"] == dict(tokens=30, attempts=2, measured=1)
    assert report["billing"]["approx_tokens"] == 900
    (folder / "exp.json").unlink()
    assert published_usage("test", tmp_path) == dict(billing=report["billing"], saved=None)
    assert published_usage("unknown", tmp_path) is None


@pytest.mark.parametrize(
    "override", [{"runs": 0}, {"temperature": True}, {"max_token": 20}, {"max_tokens": -1}]
)
def test_bad_route_parameters(override):
    from harness.generate.config import release_params

    data = {
        "runs": 1,
        "temperature": 0.1,
        "max_tokens": 100,
        "retries": 3,
        "overrides": {"m@p": override},
    }
    entries = {"legacy": {"model_key": "m", "provider": "p"}}
    with pytest.raises(ValueError, match="параметры генерации"):
        release_params(data, entries, "test")


def test_public_api_and_archived_routes():
    models = load_generation().models
    api = models["naparnik"]
    assert api.model_type == "api"
    assert api.access.adapter == "naparnik"
    assert api.id == "1c-naparnik-public-api"
    assert models["glm53_flash_coding"].model_key == models["glm53_flash"].model_key
    assert models["deepseek_coding"].model_key == models["deepseek_flash_41_1017"].model_key
    assert resolve_keys(models, ["glm-5.3-flash"], "taotoken") == ["glm53_flash_coding"]
    assert "provider_concurrency" not in load_generation().params


def test_kimi_code_membership_routes():
    models = load_generation().models
    expected = {
        "kimi-k3@kimi_code": "k3",
        "kimi-k3.1-pro@kimi_code": "k3.1-pro",
        "kimi-k3.2-flash@kimi_code": "k3.2-flash",
    }
    for address, api_id in expected.items():
        (entry,) = resolve_keys(models, [address])
        model = models[entry]
        assert model.api_id == api_id
        assert model.access.adapter == "kimi_code"
        assert model.access.endpoint == "https://api.kimi.ai/coding/v1"
        assert model.access.reasoning_effort == "high"
        assert model.capabilities["supports_tools"]
        assert not model.capabilities["supports_seed"]
        assert model.model_type == "llm"
