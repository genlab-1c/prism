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
    # Согласованный эксперимент с 512 токенами не соответствует Core.
    with pytest.raises(ValueError, match="Core"):
        require_verified_routes(result, runner.models, core_context=runner.conditions.context)
    for change in ("extra_code", "reordered", "request_id", "model", "extra_search"):
        trial = deepcopy(result)
        sample = trial["task_results"][0]["runs"][0]
        calls = sample["api_requests"]
        if change == "extra_code":
            calls.append(calls[-1])
        elif change == "reordered":
            calls.reverse()
        elif change == "request_id":
            calls[0]["request_id"] = "foreign"
        elif change == "model":
            calls[-1]["requested_model"] = "wrong"
        else:
            calls.insert(0, calls[0])
        with pytest.raises(ValueError, match="инференса"):
            require_verified_routes(trial, runner.models)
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


def test_direct_api_evidence_and_resume(tmp_path):
    from harness.generate.adapters.yandexgpt import YandexGPTAdapter
    from harness.generate.runner.engine import GenerationRunner

    class Wire:
        calls = 0

        def request(self, method, url, *, json, **kwargs):
            self.calls += 1
            if self.calls == 2:
                return HttpResponse(429, {})
            return HttpResponse(
                200,
                {
                    "result": {
                        "modelVersion": "2026-12-01",
                        "alternatives": [{"message": {"text": "BSL"}, "status": "FINAL"}],
                    }
                },
            )

    wire = Wire()
    runner = GenerationRunner(
        results_dir=tmp_path,
        sleep=lambda _: None,
        adapter_factory=lambda *_: YandexGPTAdapter(
            "private-key", "private-folder", transport=wire
        ),
    )
    args = dict(category="B", release="prism-1.1-1226", model_keys=["alice"], task_ids=["P1-1-001"])
    exp = runner.run_experiment(**args)
    result = exp.model_dump()
    assert audit_routes(result) == {"direct": 2}
    require_verified_routes(result, runner.models, core_context=runner.conditions.context)
    rows = result["task_results"][0]["runs"][0]["api_requests"]
    assert [r["status"] for r in rows] == [200, 429, 200]
    assert [r["max_tokens"] for r in rows] == [8192, 65536, 65536]
    assert all(r["requested_model"] == "aliceai-llm/latest" for r in rows)
    assert rows[-1]["model_version"] == "2026-12-01"
    assert rows[-1]["reported_model"] is None
    assert "private" not in str(rows)
    for index, field, value in [
        (0, "requested_model", "another"),
        (0, "channel", "another"),
        (0, "temperature", 0.1),
        (1, "max_tokens", 123),
        (1, "before_generation", False),
        (2, "model_version", "other"),
        (2, "reported_model", "different-name"),
        (2, "reasoning_effort", "none"),
        (2, "temperature", 0),
    ]:
        changed = deepcopy(result)
        changed["task_results"][0]["runs"][0]["api_requests"][index][field] = value
        with pytest.raises(ValueError, match="инференса"):
            require_verified_routes(changed, runner.models)
    rows.clear()
    with pytest.raises(ValueError, match="инференса"):
        require_verified_routes(result, runner.models)

    # Смена тарифа и добавление невыбранного маршрута не меняют план испытания.
    runner.pricing.prices[runner.models["alice"].id]["input"] = 1000
    runner.models["unrelated"] = runner.models["alice"].model_copy(update={"id": "extra"})
    resumed = runner.run_experiment(**args, resume=exp.experiment_name)
    assert resumed.task_results == exp.task_results
    assert wire.calls == 5
    runner.models["alice"].api_id = "different"
    with pytest.raises(ValueError, match="маршрут"):
        runner.run_experiment(**args, resume=exp.experiment_name)
    assert wire.calls == 5


def test_local_runtime_is_a_declaration(tmp_path):
    from harness.generate.runner.engine import GenerationRunner

    class Wire:
        def request(self, method, url, *, json, **kwargs):
            return HttpResponse(
                200, {"model": json["model"], "choices": [{"message": {"content": "BSL"}}]}
            )

    runner = GenerationRunner(
        results_dir=tmp_path,
        adapter_factory=lambda *_: OpenAICompatAdapter("http://localhost:9000", transport=Wire()),
    )
    entry = runner.models["gemini38_flash"]
    entry.provider = "lab"
    entry.hosting = "local"
    entry.access.endpoint = "http://localhost:9000"
    entry.inference = {"engine": "ollama", "quantization": "Q4_K_M"}
    args = dict(
        category="B", release="prism-1.1-1226", model_keys=["gemini38_flash"], task_ids=["P1-1-001"]
    )
    exp = runner.run_experiment(**args)
    pair = exp.task_results[0]
    assert pair.route["inference"] == entry.inference
    assert "localhost" not in str(pair.route)
    assert all(call["quantization"] is None for run in pair.runs for call in run.api_requests)
    assert audit_routes(exp.model_dump()) == {"direct": 2}
    entry.inference = {"engine": "ollama", "quantization": "Q8_0"}
    with pytest.raises(ValueError, match="маршрут"):
        runner.run_experiment(**args, resume=exp.experiment_name)


def test_search_refusal_needs_no_code_request(tmp_path):
    class Wire:
        def request(self, method, url, *, json, **kwargs):
            assert json["tools"] and json["reasoning_effort"] == "none"
            return HttpResponse(
                200,
                {
                    "id": "call-id",
                    "provider": "DeepInfra",
                    "model": json["model"],
                    "choices": [{"message": {"refusal": "declined"}}],
                },
            )

    runner = RoutedRunner(
        "deepinfra",
        reasoning_effort="none",
        results_dir=tmp_path,
        adapter_factory=lambda *_: OpenAICompatAdapter("https://example.test", transport=Wire()),
    )
    exp = runner.run_experiment(
        "B", model_keys=["gemini38_or"], task_ids=["P1-1-001"], release="prism-1.1-1226", runs=1
    )
    result = exp.model_dump()
    trial = result["task_results"][0]["runs"][0]
    assert trial["outcome"] == "refused" and trial["reasoning_effort"] == "none"
    require_verified_routes(result, runner.models, core_context=runner.conditions.context)
    trial["outcome"] = "solution"
    with pytest.raises(ValueError, match="инференса"):
        require_verified_routes(result, runner.models)


def test_one_model_cannot_use_two_providers_in_one_experiment(tmp_path):
    from harness.generate.runner.engine import GenerationRunner

    runner = GenerationRunner(results_dir=tmp_path, adapter_factory=lambda *_: pytest.fail("API"))
    keys = ["gemini38_flash", "gemini38_or"]
    args = dict(category="B", release="prism-1.1-1226", task_ids=["P1-1-001"])
    for key in keys:
        assert runner.estimate(**args, model_keys=[key])["pairs"] == 1
    for action in (runner.estimate, runner.run_experiment):
        with pytest.raises(ValueError, match="отдельные эксперименты"):
            action(**args, model_keys=keys)
    assert not list(tmp_path.iterdir())
