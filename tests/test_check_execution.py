"""Проверка выбора инструментов и лимитов без запуска платформы."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from harness.evaluation import check, orchestrate
from harness.execute.onec.runner import OneCRunResult
from harness.score.metrics import load_protocol_l1


def unexpected(*args, **kwargs):
    pytest.fail("Запрошен инструмент другой категории")


def test_platform_selection_uses_onec_only(tmp_path, monkeypatch):
    monkeypatch.setattr(check, "get_runner", unexpected)
    monkeypatch.setattr(check.bsl_ls, "available", unexpected)
    monkeypatch.setattr(check.onec, "available", lambda: True)
    monkeypatch.setattr(
        check.onec,
        "run_candidate",
        lambda *a: OneCRunResult(status="ok", passed=3, total=3, db_touched=False),
    )
    monkeypatch.setenv("PRISM_CONCURRENCY", "1")
    pool = Mock(wraps=check.ThreadPoolExecutor)
    monkeypatch.setattr(check, "ThreadPoolExecutor", pool)
    canonical = tmp_path / "canonical.bsl"
    canonical.write_text("test")
    task = SimpleNamespace(
        id="B1",
        canonical=canonical,
        testable=True,
        category="B",
        dir=tmp_path,
        entry_point_patterns=[],
        lock_order_check=False,
        perf=None,
    )
    section = check._run_canonicals([task], load_protocol_l1(), tmp_path)
    assert "P=нет замера" in section["items"][0][1]
    pool.assert_called_once_with(max_workers=1)
    assert orchestrate.evaluation_workers() == 1
    assert len(check._check_instruments({"B"})["items"]) == 1


def test_algorithm_selection_skips_onec(monkeypatch):
    monkeypatch.setattr(check.onec, "available", unexpected)
    monkeypatch.setattr(
        check, "get_runner", lambda: SimpleNamespace(available=lambda: True, name="mock")
    )
    monkeypatch.setattr(check.bsl_ls, "available", lambda: True)
    monkeypatch.setattr(check.bsl_ls, "describe", lambda: "mock")
    assert len(check._check_instruments({"A"})["items"]) == 2


@pytest.mark.parametrize("value,expected", [(None, 4), (0, 0), (6, 6)])
def test_anchor_limit_respects_zero(value, expected):
    protocol = load_protocol_l1()
    protocol.o_b_scoring_for("rows").anchor_max = value
    assert check._anchor_limit(protocol, "rows") == expected


def test_dynamic_check_validates_only_selected_packages(monkeypatch):
    tasks = [SimpleNamespace(id=key, category="B") for key in ("B1", "B2")]
    monkeypatch.setattr(check, "load_tasks", lambda **kw: tasks)
    monkeypatch.setattr(check, "_check_contracts", lambda *a: {"items": []})
    validate = Mock(return_value={"items": []})
    monkeypatch.setattr(check, "_check_tasks", validate)
    monkeypatch.setattr(check, "_check_canonicals", lambda *a: {"items": []})
    monkeypatch.setattr(check, "_check_instruments", lambda *a: {"items": []})
    monkeypatch.setattr(
        check.onec,
        "verify_platform",
        lambda profile: {"build": profile.platform.build, "image_id": "test"},
    )
    _, ok = check.run_checks(only={"B1"})
    assert ok
    assert validate.call_args.kwargs["tasks"] == tasks[:1]
