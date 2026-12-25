"""Параллельность выбирается отдельно от условий генерации."""

from pathlib import Path

import pytest

from harness.generate.config import load_generation
from harness.settings import execution_settings, worker_limit


@pytest.fixture
def config(monkeypatch):
    for key in (
        "PRISM_CONCURRENCY",
        "PRISM_GENERATION_CONCURRENCY",
        "PRISM_SCORE_CONCURRENCY",
        "PRISM_CHECK_CONCURRENCY",
    ):
        monkeypatch.delenv(key, raising=False)
    return execution_settings()


@pytest.mark.parametrize(
    "stage,key,default",
    [
        ("generation", "PRISM_GENERATION_CONCURRENCY", 4),
        ("scoring", "PRISM_SCORE_CONCURRENCY", 2),
        ("validation", "PRISM_CHECK_CONCURRENCY", 2),
    ],
)
def test_priority(config, monkeypatch, stage, key, default):
    assert worker_limit(config, stage) == (default, "config/execution.yaml")
    monkeypatch.setenv("PRISM_CONCURRENCY", "7")
    assert worker_limit(config, stage)[0] == (4 if stage == "generation" else 7)
    monkeypatch.setenv(key, "3")
    assert worker_limit(config, stage) == (3, key)
    assert worker_limit(config, stage, 5) == (5, "CLI")
    monkeypatch.setenv(key, "-1")
    with pytest.raises(ValueError, match=key):
        worker_limit(config, stage)


@pytest.mark.parametrize("value", ["true", "0", "-1", "1.5", '"2"'])
def test_invalid_limits(tmp_path, value):
    (tmp_path / "config").mkdir()
    (tmp_path / "config/execution.yaml").write_text(
        "concurrency: {generation: 4, scoring: 2, validation: 2}\n"
        "providers: {naparnik: {concurrency: " + value + "}}"
    )
    with pytest.raises(ValueError, match="providers.naparnik.concurrency"):
        execution_settings(tmp_path)


def test_profiles_exclude_scheduler():
    for params in load_generation().profiles.values():
        assert not {"concurrency", "provider_concurrency"}.intersection(params)


@pytest.mark.parametrize(
    "release,category,task", [("prism-1.0-0626", "A", "A1"), ("prism-1.1-1226", "B", "P1-1-001")]
)
def test_resume_keeps_completed_answers(tmp_path, monkeypatch, release, category, task):
    from harness.generate.runner.mock import build_mock_runner

    initial = build_mock_runner("stub", release=release, verbose=False, concurrency=1)
    initial.results_dir = tmp_path
    first = initial.run_experiment(category, release=release, task_ids=[task])
    from harness import settings

    monkeypatch.delenv("PRISM_GENERATION_CONCURRENCY", raising=False)
    (tmp_path / "config").mkdir()
    (tmp_path / "config/execution.yaml").write_text(
        "concurrency: {generation: 3, scoring: 1, validation: 5}\n"
        "providers: {naparnik: {concurrency: 2}}"
    )
    monkeypatch.setattr(settings, "execution_settings", lambda: execution_settings(tmp_path))
    resumed = build_mock_runner("stub", release=release, verbose=False)
    resumed.results_dir = tmp_path
    assert resumed.concurrency == 3
    assert initial._provider_limits["naparnik"] == 1
    assert resumed._provider_limits["naparnik"] == 2
    resumed.adapter_factory = lambda *_: pytest.fail("Повторная генерация")
    last = resumed.run_experiment(
        category, release=release, task_ids=[task], resume=first.experiment_name
    )
    assert first.task_results == last.task_results
    for part in ("generation", "scoring"):
        assert "config/execution.yaml" not in first.audit.get(part, {})
        assert first.audit.get(part) == last.audit.get(part)


def test_controls_run_in_parallel_with_isolated_directories(monkeypatch, tmp_path):
    from threading import Barrier
    from types import SimpleNamespace

    from harness.evaluation import check

    controls = tmp_path / "controls"
    controls.mkdir()
    plan = SimpleNamespace(
        passed={"first.bsl": 1, "second.bsl": 1},
        total=1,
        platform_error_tests={},
        lock_before_read={},
    )
    for name in plan.passed:
        (controls / name).write_text(name)
    barrier = Barrier(2, timeout=5)

    def fake_run(code, task_dir, work, patterns):
        assert work.name == Path(code).stem
        barrier.wait()
        return SimpleNamespace(
            status="ok",
            compile_error_lines=[],
            platform_errors=[],
            platform_error_tests=0,
            passed=1,
            total=1,
        )

    monkeypatch.setattr(check, "load_controls", lambda task: plan)
    monkeypatch.setattr(check.onec, "available", lambda: True)
    monkeypatch.setattr(check.onec, "run_candidate", fake_run)
    task = SimpleNamespace(id="T", category="B", dir=tmp_path, entry_point_patterns=[])
    items = check._check_controls([task], 2)["items"]
    assert [s for s, _ in items] == ["ok", "ok"]
    assert "first.bsl" in items[0][1]
