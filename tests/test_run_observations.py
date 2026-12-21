from types import SimpleNamespace
from unittest.mock import MagicMock

from harness.cli.progress.generation import ActivePair, _stage, _timer
from harness.experiments import endpoint_catalog as catalog
from harness.experiments.repetition import repeated_reasoning


def test_repetition_requires_long_repeated_reasoning():
    assert repeated_reasoning({"reasoning": "word " * 1000}) > 0.95
    assert repeated_reasoning({"reasoning": " ".join(map(str, range(1000)))}) is None
    assert repeated_reasoning({"response": "word " * 1000}) is None


def test_endpoint_catalog_is_separate_and_exact(tmp_path, monkeypatch):
    profile = {"gateway": "openrouter", "endpoint": "chosen"}
    route = {"api_id": "dev/model", "provider": "openrouter", "inference_profile": profile}
    endpoint = {"tag": "chosen/fp8", "quantization": "fp8"}
    assert (
        catalog.advertised([endpoint, {"tag": "chosen/bf16", "quantization": "bf16"}], "chosen")
        is None
    )
    assert catalog.advertised([endpoint], "other") is None
    client = MagicMock()
    session = client.return_value.__enter__.return_value
    session.get.return_value = SimpleNamespace(
        status_code=200, json=lambda: {"data": {"id": "dev/model", "endpoints": [endpoint]}}
    )
    monkeypatch.setattr(catalog.requests, "Session", client)
    catalog.capture(tmp_path, {"audit": {"generation_routes": {"alias": route}}})
    row = catalog.public_entry(tmp_path, "alias", route)
    assert row["advertised_quantization"] == "fp8"
    assert set(row) == {"advertised_quantization", "catalog_date"}
    assert session.trust_env is False
    profile["endpoint"] = "other"
    assert catalog.public_entry(tmp_path, "alias", route) == {}


def test_clock_starts_at_request(monkeypatch):
    monkeypatch.setattr("harness.cli.progress.generation.time.monotonic", lambda: 500)
    pair = ActivePair("a", "b", "m", 2, 1, stage_started=195, stage="Генерация BSL · ожидание API")
    assert _timer(pair) == "05:05" and "API" in _stage(pair)
