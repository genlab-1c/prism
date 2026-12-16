import json
from copy import deepcopy

import pytest

from harness.evaluation.inference import audit_routes, require_verified_routes
from harness.generate.adapters.openai_compat import OpenAICompatAdapter
from harness.generate.adapters.transport import HttpResponse
from harness.generate.runner.openrouter_route import RoutedRunner
from harness.schemas.inference import InferenceProfile


@pytest.mark.parametrize(
    ("actual", "expected"),
    [
        ("DeepInfra", "unverified"),
        ("DeepInfra/fp8", "verified"),
        ("deepinfra/fp4", "mismatch"),
        ("other", "mismatch"),
        (None, "unverified"),
    ],
)
def test_route_evidence(actual, expected):
    profile = InferenceProfile(gateway="aitunnel", endpoint="deepinfra/fp8")
    assert profile.status(actual) == expected


@pytest.mark.parametrize(
    ("channel", "key"), [("aitunnel", "gemini38_flash"), ("openrouter", "gemini38_or")]
)
def test_controlled_run(tmp_path, channel, key):
    class Wire:
        def request(self, method, url, *, json, **kwargs):
            assert json["provider"] == {
                "only": ["deepinfra/fp8"],
                "quantizations": ["fp8"],
                "allow_fallbacks": False,
                "require_parameters": True,
            }
            assert json["reasoning_effort"] == "medium"
            if json.get("tools"):
                assert json["max_tokens"] == 512
                msg = {
                    "tool_calls": [
                        {
                            "id": "f",
                            "function": {"name": "finish_research", "arguments": "{}"},
                        }
                    ]
                }
            else:
                assert json["max_tokens"] == 65536
                msg = {"content": "private"}
            return HttpResponse(
                200,
                {
                    "provider": "DeepInfra/fp8",
                    "quantization": "FP8",
                    "choices": [{"message": msg}],
                    "usage": {"cost": 1, "cost_rub": 12},
                },
            )

    runner = RoutedRunner(
        "deepinfra/fp8",
        512,
        gateway=channel,
        quantization="fp8",
        reasoning_effort="medium",
        results_dir=tmp_path,
        adapter_factory=lambda *_: OpenAICompatAdapter("https://example.test", "secret", Wire()),
    )
    args = dict(
        category="B",
        model_keys=[key],
        task_ids=["P1-1-001"],
        release="prism-1.1-1226",
        runs=2,
    )
    exp = runner.run_experiment(**args)
    result = exp.model_dump()
    assert audit_routes(result) == {"verified": 2}
    require_verified_routes(result, runner.models)
    for value, verdict in [(None, "unverified"), ("fp4", "mismatch")]:
        variant = deepcopy(result)
        call = variant["task_results"][0]["runs"][1]["api_requests"][-1]
        assert call["quantization"] == call["requested_quantization"] == "fp8"
        call["quantization"] = value
        assert audit_routes(variant)[verdict] == 1
        with pytest.raises(ValueError, match="инференса"):
            require_verified_routes(variant, runner.models)
    for field in ("generation_routes", "route"):
        damaged = deepcopy(result)
        del damaged["audit"][field]
        with pytest.raises(ValueError, match="инференса"):
            require_verified_routes(damaged, runner.models)
    damaged = deepcopy(result)
    trial = damaged["task_results"][0]["runs"][1]
    trial["api_requests"] = trial["api_requests"][-1:]
    trial["context_trace"] = []
    trial["context_tokens_total"] = 0
    with pytest.raises(ValueError, match="инференса"):
        require_verified_routes(damaged, runner.models)
    missing = deepcopy(result)
    missing["task_results"][0]["runs"][0]["context_trace"] = []
    with pytest.raises(ValueError, match="инференса"):
        require_verified_routes(missing, runner.models)
    changed = deepcopy(result)
    changed["task_results"][0]["runs"][1]["api_requests"][-1]["provider"] += "/other"
    with pytest.raises(ValueError, match="инференса"):
        require_verified_routes(changed, runner.models)
    path = next(tmp_path.glob(f"*.{channel}.jsonl"))
    text = path.read_text()
    assert "private" not in text and "secret" not in text
    rows = [json.loads(line) for line in text.splitlines()]
    assert [r["stage"] for r in rows] == ["metadata", "code"] * 2
    if channel == "aitunnel":
        assert runner.journal.rub == 48 and runner.journal.cost == 0
    run = result["task_results"][0]["runs"][0]
    run["api_requests"][0]["provider"] = "other"
    assert audit_routes(result) == {"verified": 1, "mismatch": 1}
    run["api_requests"][0]["provider"] = "DeepInfra"
    assert audit_routes(result) == {"verified": 1, "unverified": 1}
    run["api_requests"].clear()
    assert audit_routes(result) == {"verified": 1, "unverified": 1}
    runner.run_experiment(**args, resume=exp.experiment_name)
    assert path.read_text() == text


def test_endpoint_preview(capsys):
    from harness.cli.app import main

    args = [
        "run",
        "--category",
        "B",
        "--release",
        "prism-1.1-1226",
        "--tasks",
        "P1-1-001",
        "--models",
        "gemini-3.8-flash@aitunnel",
        "--dry-run",
        "--json",
    ]
    assert main(args + ["--endpoint", "deepinfra/fp8", "--reasoning-effort", "low"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["plan"]["endpoint"] == "deepinfra/fp8"
    profile = data["routes"][0]["inference_profile"]
    assert profile["gateway"] == "aitunnel" and profile["reasoning_effort"] == "low"
    assert profile["allow_fallbacks"] is False
    assert profile["metadata_max_tokens"] == 8192
    assert main(args + ["--quantization", "fp8"]) != 0
    assert main(args + ["--endpoint", "deepinfra/fp8", "--quantization", "fp4"]) != 0
    capsys.readouterr()
    assert main(args + ["--endpoint", "deepinfra", "--quantization", "fp8"]) == 0
    assert json.loads(capsys.readouterr().out)["plan"]["quantization"] == "fp8"
    assert main(args + ["--reasoning-effort", "low"]) != 0
    assert main(args + ["--openrouter-provider", "deepinfra"]) != 0


def test_endpoint_rejects_malformed_slugs():
    for endpoint in ("", "a,b", "https://example.org", "x//fp8", "foo\nbar"):
        with pytest.raises(ValueError):
            InferenceProfile(gateway="openrouter", endpoint=endpoint)


def test_release_retry_default_and_override(monkeypatch, capsys):
    from harness.cli.app import main
    from harness.generate import config
    from harness.generate.runner import engine

    gen = config.load_generation()
    gen.profiles["prism-1.1-1226"]["retries"] = 7
    monkeypatch.setattr(engine, "load_generation", lambda: gen)
    args = "run --release prism-1.1-1226 --category B --models gemini38_or --tasks P1-1-001 --dry-run --json".split()
    for flags, expected in (([], 7), (["--retries", "0"], 0)):
        assert main(args + flags) == 0
        data = json.loads(capsys.readouterr().out)
        assert data["plan"]["retries"] == expected
        assert data["attempts"] == 2


def test_quantization_requires_explicit_evidence():
    profile = InferenceProfile(gateway="openrouter", endpoint="deepinfra", quantization="fp8")
    assert profile.status("DeepInfra/fp8") == "unverified"
    assert profile.status("DeepInfra/fp4", "fp8") == "mismatch"
    assert profile.status("DeepInfra", "FP8") == "verified"
    assert profile.status("DeepInfra", "int8") == "mismatch"
    assert profile.status("DeepInfra", "unknown") == "unverified"
