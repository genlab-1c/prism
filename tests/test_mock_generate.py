"""Сухой прогон генерации (prism generate --mock) — офлайн, без сети и ключей."""

from __future__ import annotations

from harness.generate.adapters.mock import MockAdapter
from harness.generate.runner.mock import MOCK_ID, build_mock_runner
from harness.generate.types import ChatMessage


def test_mock_adapter_returns_mapped_response_else_stub():
    adapter = MockAdapter({"условие A": "```bsl\nЭТАЛОН\n```"}, stub="ЗАГЛУШКА")
    hit = adapter.chat("mock/echo", [ChatMessage.user("условие A")])
    miss = adapter.chat("mock/echo", [ChatMessage.user("неизвестный промпт")])
    assert hit.success and "ЭТАЛОН" in hit.content
    assert miss.content == "ЗАГЛУШКА"
    assert hit.tokens_total > 0  # токены проставлены (грубо), стоимость считается отдельно


def test_mock_canonical_run_uses_canonical_per_task_offline():
    """Весь конвейер A проходит офлайн; ответ каждой пары — эталон именно её задачи."""
    runner = build_mock_runner("canonical", release="prism-1.0-0626", verbose=False)
    exp = runner.run_experiment(
        "A", release="prism-1.0-0626", write=False
    )  # write=False — без записи в results/

    assert exp.tasks_count > 0
    assert exp.models_used == ["mock (эталон)"]
    assert exp.total_cost == 0.0
    for tr in exp.task_results:
        assert tr.model_id == MOCK_ID
        assert tr.runs and tr.runs[0].success
        assert tr.runs[0].response.startswith("```bsl")


def test_mock_stub_run_returns_stub_for_all():
    runner = build_mock_runner("stub", release="prism-1.0-0626", verbose=False)
    exp = runner.run_experiment("A", release="prism-1.0-0626", write=False)
    assert exp.task_results
    for tr in exp.task_results:
        assert "не реализовано" in tr.runs[0].response


def test_mock_uses_release_defaults_for_estimate_and_run():
    for release, task, expected in [
        ("prism-1.0-0626", "B1", 1),
        ("prism-1.1-1226", "P1-1-001", 2),
    ]:
        runner = build_mock_runner("stub", release=release, verbose=False)
        selection = dict(category="B", release=release, task_ids=[task])
        assert runner.estimate(**selection)["attempts"] == expected
        result = runner.run_experiment(**selection, write=False)
        assert len(result.task_results[0].runs) == expected
        assert runner.estimate(**selection, runs=3)["attempts"] == 3
