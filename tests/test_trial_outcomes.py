"""ADR-0006. Запросы к провайдеру заменены локальным транспортом."""

import pytest

from harness.experiments.registry import inspect_run
from harness.generate.adapters.openai_compat import OpenAICompatAdapter
from harness.generate.adapters.transport import HttpResponse
from harness.generate.runner.checkpoints import Checkpoints
from harness.generate.runner.engine import GenerationRunner

ARGS = dict(
    category="B", model_keys=["gemini38_or"], task_ids=["P1-1-001"], release="prism-1.1-1226"
)


def answer(content="", finish="stop", refusal=None):
    return HttpResponse(
        200,
        {
            "choices": [
                {"message": {"content": content, "refusal": refusal}, "finish_reason": finish}
            ],
            "usage": {"completion_tokens": 9},
        },
    )


class Wire:
    def __init__(self, *answers, search=None):
        self.answers = iter(answers)
        self.search = search
        self.calls = []

    def request(self, method, url, *, json, **kwargs):
        self.calls.append(json)
        if "tools" in json:
            return self.search or answer("Поиск завершён")
        return next(self.answers)


def runner_for(path, wire):
    adapter = OpenAICompatAdapter("https://example.test", transport=wire)
    return GenerationRunner(
        adapter_factory=lambda *_: adapter, results_dir=path, sleep=lambda _: None
    )


@pytest.mark.parametrize(
    ("reply", "outcome"),
    [
        (answer(finish="length"), "token_limit"),
        (answer(refusal="declined"), "refused"),
        (answer("Функция Тест(", finish="length"), "solution"),
        (answer(), "unresolved"),
        (answer(finish="content_filter"), "unresolved"),
        (HttpResponse(504, {}), "unresolved"),
        (HttpResponse(429, {"usage": {"completion_tokens": 5}}), "unresolved"),
    ],
)
def test_resume_preserves_both_trials(tmp_path, reply, outcome):
    wire = Wire(answer("первый ответ"), reply)
    runner = runner_for(tmp_path, wire)
    exp = runner.run_experiment(**ARGS)
    assert len(wire.calls) == 4
    first, second = exp.task_results[0].runs
    assert first.outcome == "solution"
    assert second.outcome == outcome
    assert second.completed == (outcome != "unresolved")
    assert bool(second.response_hash) == (outcome == "solution")
    assert bool(exp.audit["missing"]) == (outcome == "unresolved")
    status = inspect_run(tmp_path / f"{exp.experiment_name}.json", details=True)
    assert status["generation"]["completed"] == (1 if outcome == "unresolved" else 2)
    assert status["attempts"][1]["outcome"] == outcome
    assert wire.calls[0]["messages"] == wire.calls[2]["messages"]
    assert wire.calls[0]["session_id"] != wire.calls[2]["session_id"]
    assert len(second.api_requests) == 2
    resumed = runner.run_experiment(**ARGS, resume=exp.experiment_name)
    rebuilt = runner.rebuild_from_parts(exp.experiment_name)
    for result in (resumed, rebuilt):
        assert result.task_results[0].runs == [first, second]
        assert result.audit["missing"] == exp.audit["missing"]
        assert result.total_tokens == exp.total_tokens
    assert len(wire.calls) == 4


def test_preprocessing_rejection_retries_only_code(tmp_path):
    wire = Wire(HttpResponse(429, {}), answer("решение"))
    exp = runner_for(tmp_path, wire).run_experiment(**ARGS, runs=1)
    assert len(wire.calls) == 3
    assert wire.calls[1] == wire.calls[2]
    run = exp.task_results[0].runs[0]
    assert run.outcome == "solution"
    assert [r["status"] for r in run.api_requests] == [200, 429, 200]


@pytest.mark.parametrize(
    ("reply", "outcome", "count"),
    [
        (answer(finish="length"), "solution", 2),
        (answer(refusal="declined"), "refused", 1),
        (answer(), "unresolved", 1),
    ],
)
def test_search_does_not_consume_extra_trial(tmp_path, reply, outcome, count):
    wire = Wire(answer("решение"), search=reply)
    runner = runner_for(tmp_path, wire)
    exp = runner.run_experiment(**ARGS, runs=1)
    assert exp.task_results[0].runs[0].outcome == outcome
    runner.run_experiment(**ARGS, runs=1, resume=exp.experiment_name)
    assert len(wire.calls) == count


def test_refusal_cannot_be_replaced_by_another_empty_outcome(tmp_path):
    runner = runner_for(tmp_path, Wire(answer(refusal="declined")))
    exp = runner.run_experiment(**ARGS, runs=1)
    files = Checkpoints(tmp_path, exp.experiment_name)
    pair = exp.task_results[0]
    pair.runs[0].outcome = "unresolved"
    files.save_part("gemini38_or", pair)
    with pytest.raises(ValueError, match="Изменился сохранённый"):
        runner.run_experiment(**ARGS, runs=1, resume=exp.experiment_name)


def test_interrupted_request_is_not_sent_again(tmp_path):
    class Interrupted(Wire):
        def request(self, method, url, *, json, **kwargs):
            if "tools" not in json:
                self.calls.append(json)
                raise KeyboardInterrupt
            return super().request(method, url, json=json, **kwargs)

    wire = Interrupted()
    runner = runner_for(tmp_path, wire)
    with pytest.raises(KeyboardInterrupt):
        runner.run_experiment(**ARGS, runs=1)
    name = next(tmp_path.glob("experiment_*.json")).stem
    resumed = runner.run_experiment(**ARGS, runs=1, resume=name)
    run = resumed.task_results[0].runs[0]
    assert len(wire.calls) == 2
    assert run.outcome == "unresolved" and resumed.audit["missing"]
    assert run.context_tokens_output == 9
    assert run.generation_messages == wire.calls[-1]["messages"]


def test_reject_route_without_tools_before_search(tmp_path):
    wire = Wire()
    runner = runner_for(tmp_path, wire)
    runner.models["gemini38_or"].capabilities["supports_tools"] = False
    with pytest.raises(ValueError, match="инструмент"):
        runner.estimate(**ARGS)
    assert not wire.calls


def test_resume_checks_retry_budget_before_any_call(tmp_path):
    wire = Wire(answer("решение"))
    runner = runner_for(tmp_path, wire)
    exp = runner.run_experiment(**ARGS, runs=1)
    assert exp.prompt_profile["code_retries"] == 3
    assert exp.prompt_profile["metadata_retries"] == 5
    runner.retries = 1
    with pytest.raises(ValueError, match="протокол генерации"):
        runner.run_experiment(**ARGS, runs=1, resume=exp.experiment_name)
    assert len(wire.calls) == 2


@pytest.mark.parametrize("stage", ["metadata", "code"])
def test_payment_required_pauses_new_trials_and_resume_keeps_evidence(tmp_path, stage):
    denied = HttpResponse(402, {"error": {"message": "insufficient credits"}})
    wire = (
        Wire(denied, answer("решение"))
        if stage == "code"
        else Wire(answer("решение"), search=denied)
    )
    runner = runner_for(tmp_path, wire)
    exp = runner.run_experiment(**ARGS)
    (first,) = exp.task_results[0].runs
    assert first.outcome == "unresolved"
    assert first.api_requests[-1]["stage"] == stage
    assert first.api_requests[-1]["status"] == 402
    assert len(wire.calls) == (2 if stage == "code" else 1)
    summary = tmp_path / f"{exp.experiment_name}.json"
    status = inspect_run(summary)["generation"]
    assert status["http_402"] == status["unstarted"] == 1
    wire.search = None
    before = len(wire.calls)
    resumed = runner.run_experiment(**ARGS, resume=exp.experiment_name)
    old, new = resumed.task_results[0].runs
    assert old == first and new.completed
    assert len(wire.calls) == before + 2
    assert inspect_run(summary)["generation"]["unresolved"] == 1


def test_timeout_without_confirmation_does_not_retry_or_block_next_trial(tmp_path):
    class TimeoutWire(Wire):
        def request(self, method, url, *, json, **kwargs):
            if len(self.calls) == 1:
                self.calls.append(json)
                raise TimeoutError("timeout")
            return super().request(method, url, json=json, **kwargs)

    wire = TimeoutWire(answer("решение"))
    runner = runner_for(tmp_path, wire)
    exp = runner.run_experiment(**ARGS)
    failed, completed = exp.task_results[0].runs
    assert failed.outcome == "unresolved" and completed.completed
    assert failed.api_requests[-1]["error_type"] == "TimeoutError"
    runner.run_experiment(**ARGS, resume=exp.experiment_name)
    assert len(wire.calls) == 4


def test_parallel_payment_failure_preserves_inflight_responses(tmp_path, monkeypatch):
    from threading import Barrier, Event

    from harness.generate.usage.budget import CostMeter

    started = Barrier(4, timeout=10)
    paused = Event()
    pause = CostMeter.pause

    def notify(meter):
        pause(meter)
        paused.set()

    monkeypatch.setattr(CostMeter, "pause", notify)

    class ParallelWire(Wire):
        def request(self, method, url, *, json, **kwargs):
            self.calls.append(json)
            if "tools" in json:
                return answer("Поиск завершён")
            if started.wait() == 0:
                return HttpResponse(402, {})
            assert paused.wait(timeout=10)
            return answer("решение")

    wire = ParallelWire()
    runner = runner_for(tmp_path, wire)
    runner.concurrency = 4
    exp = runner.run_experiment(**{**ARGS, "task_ids": None})
    assert len(wire.calls) == 8
    runs = [r for pair in exp.task_results for r in pair.runs]
    assert len(runs) == 4 and sum(r.completed for r in runs) == 3
    assert sum(r.api_requests[-1]["status"] == 402 for r in runs) == 1


@pytest.mark.parametrize("effort", [None, "high"])
def test_gpt_oss_core_profile_on_both_stages(tmp_path, effort):
    from harness.generate.runner.openrouter_route import RoutedRunner

    wire = Wire(answer("решение"), answer("решение"))
    runner = RoutedRunner(
        "coreweave",
        reasoning_effort=effort,
        results_dir=tmp_path,
        adapter_factory=lambda *_: OpenAICompatAdapter("https://example.test", transport=wire),
    )
    exp = runner.run_experiment(**{**ARGS, "model_keys": ["gpt_oss120b_or"]})
    assert len(wire.calls) == 4
    assert [r["max_tokens"] for r in wire.calls] == [8192, 65536] * 2
    assert [r["temperature"] for r in wire.calls] == [0, 0.1] * 2
    assert all(r["reasoning_effort"] == (effort or "medium") for r in wire.calls)
    assert all(not r.get("stream") for r in wire.calls)
    assert all(
        r["provider"]
        == {"only": ["coreweave"], "allow_fallbacks": False, "require_parameters": True}
        for r in wire.calls
    )
    assert all(r.reasoning_effort == (effort or "medium") for r in exp.task_results[0].runs)
