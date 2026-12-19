import json

import pytest

from harness.generate.adapters.openai_compat import OpenAICompatAdapter
from harness.generate.adapters.transport import HttpResponse
from harness.generate.runner.openrouter_route import RoutedRunner


def test_route_logs_empty_retry_and_resume(tmp_path):
    class Stub:
        calls = 0

        def request(self, method, url, *, json, **kwargs):
            assert json["provider"] == {"only": ["doubleword"], "allow_fallbacks": False}
            self.calls += 1
            empty = self.calls == 1
            return HttpResponse(
                200,
                {
                    "provider": "Doubleword",
                    "usage": {"cost": 0.02 if empty else 0.01, "completion_tokens": 10},
                    "choices": [
                        {
                            "finish_reason": "length" if empty else "stop",
                            "message": {"content": "" if empty else "private code"},
                        }
                    ],
                },
            )

    stub = Stub()
    runner = RoutedRunner(
        "doubleword",
        results_dir=tmp_path,
        verbose=True,
        sleep=lambda _: None,
        adapter_factory=lambda *_: OpenAICompatAdapter("https://example.test", "secret", stub),
    )
    args = dict(
        category="A", release="prism-1.0-0626", model_keys=["ergo_10_or"], task_ids=["A1"], runs=1
    )
    exp = runner.run_experiment(**args)
    assert len(exp.task_results) == 1
    runner.run_experiment(**args, resume=exp.experiment_name)
    assert stub.calls == 2
    text = next(tmp_path.glob("*.openrouter.jsonl")).read_text()
    assert "private code" not in text and "secret" not in text
    rows = [json.loads(line) for line in text.splitlines()]
    assert [row["empty"] for row in rows] == [True, False]
    assert [row["finish_reason"] for row in rows] == ["length", "stop"]
    assert all(row["run"] == 1 and row["task_id"] == "A1" for row in rows)
    assert runner.journal.cost == pytest.approx(0.03)
    assert rows[0]["session_id"] and rows[0]["session_id"] == rows[1]["session_id"]
    assert exp.api_usage["openrouter"]["code"]["known_cost_usd"] == pytest.approx(0.03)
    assert exp.api_usage["openrouter"]["code"]["requests"] == 2


def test_metadata_budget_only_for_tools(tmp_path):
    from types import SimpleNamespace

    from harness.generate.runner.openrouter_route import RoutedTransport, RouteJournal

    class Stub:
        def request(self, method, url, *, json):
            assert json["max_tokens"] == (16384 if json.get("tools") else 65536)
            return HttpResponse(200, {})

    path = tmp_path / "events.jsonl"
    pair = SimpleNamespace(task_id="test", run=1)
    transport = RoutedTransport(Stub(), "doubleword", RouteJournal(), path, pair, "test", 16384)
    body = {"tools": [{"type": "function"}], "max_tokens": 4096}
    transport.request("POST", "test", json=body)
    assert body["max_tokens"] == 4096
    transport.request("POST", "test", json={"max_tokens": 65536})
    assert [json.loads(line)["max_tokens"] for line in path.read_text().splitlines()] == [
        16384,
        65536,
    ]


def test_route_catalog_has_params_and_prices():
    from harness.generate.config import load_generation
    from harness.generate.usage.pricing import load_pricing

    gen = load_generation()
    pricing = load_pricing()
    for key, model in gen.models.items():
        if model.access.adapter == "openrouter":
            assert key in gen.params["model_params"]
            assert pricing.known(model.id)


@pytest.mark.parametrize("provider,limit", [("other", 512), ("same", 1024)])
def test_resume_checks_route_before_request(tmp_path, provider, limit):
    def offline(*_):
        pytest.fail("Запрос к модели")

    args = dict(
        category="B",
        model_keys=["gemini38_or"],
        task_ids=["P1-1-001"],
        release="prism-1.1-1226",
        runs=1,
    )
    first = RoutedRunner("same", 512, results_dir=tmp_path, max_cost=0, adapter_factory=offline)
    exp = first.run_experiment(**args)
    assert exp.audit["route"] == {"provider": "same", "metadata_max_tokens": 512}
    second = RoutedRunner(provider, limit, results_dir=tmp_path, adapter_factory=offline)
    with pytest.raises(ValueError, match="маршрут"):
        second.run_experiment(**args, resume=exp.experiment_name)
