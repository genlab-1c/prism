"""Журналы не должны изменять результаты и смешивать разделы банка."""

import json

import pytest

from harness.bank import holdout
from harness.evaluation.orchestrate import run
from harness.generate.runner.openrouter_route import RoutedRunner, RouteJournal
from harness.utils.events import Events


@pytest.mark.parametrize("route", [False, True])
@pytest.mark.parametrize("link", ["symlink", "hardlink"])
def test_journal_rejects_file_alias(tmp_path, link, route):
    original = tmp_path / "result.json"
    original.write_text("{}")
    log = tmp_path / "events.jsonl"
    if link == "symlink":
        log.symlink_to(original)
    else:
        log.hardlink_to(original)
    with pytest.raises(ValueError, match="журнала"):
        if route:
            RouteJournal().append(log, {"cost_usd": 1})
        else:
            Events(log).emit("start")
    assert original.read_text() == "{}"


def test_append_keeps_previous_events(tmp_path):
    log = tmp_path / "events.jsonl"
    for event in ("начало", "конец"):
        Events(log).emit(event)
    assert [json.loads(line)["event"] for line in log.read_text().splitlines()] == [
        "начало",
        "конец",
    ]


@pytest.mark.parametrize("split", ["holdout", "all"])
def test_private_score_log_stays_inside_results(tmp_path, monkeypatch, split):
    private = tmp_path / "private"
    private.mkdir()
    monkeypatch.setenv("PRISM_HOLDOUT_ROOT", str(private))
    with holdout.session(split):
        outside = tmp_path / "public"
        link = holdout.storage() / "results" / "link"
        link.symlink_to(tmp_path, target_is_directory=True)
        for folder in (outside, link / "public"):
            with pytest.raises(ValueError, match="хранилища"):
                run(tmp_path / "missing.json", "core", None, event_path=folder / "score.jsonl")
        assert not outside.exists()


def test_route_checks_log_before_contacting_model(tmp_path):
    def offline(*_):
        pytest.fail("Модель вызвана до проверки журнала")

    runner = RoutedRunner("example", results_dir=tmp_path, adapter_factory=offline, max_cost=0)
    args = dict(
        category="B",
        model_keys=["gemini38_or"],
        task_ids=["P1-1-001"],
        release="prism-1.1-1226",
        runs=1,
    )
    first = runner.run_experiment(**args)
    (tmp_path / f"{first.experiment_name}.openrouter.jsonl").symlink_to(tmp_path / "other.json")
    runner.max_cost = None
    with pytest.raises(ValueError, match="журнала"):
        runner.run_experiment(**args, resume=first.experiment_name)
    assert not (tmp_path / "other.json").exists()
