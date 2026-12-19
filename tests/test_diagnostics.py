"""Файлы диагностики, приватность и независимость протокола событий."""

import json
import logging
from concurrent.futures import ThreadPoolExecutor

import pytest

from harness.bank import holdout
from harness.cli.app import main
from harness.utils import diagnostics
from harness.utils.events import Events


@pytest.fixture
def folder(monkeypatch, tmp_path):
    monkeypatch.setattr(holdout, "storage", lambda *a: tmp_path)
    monkeypatch.delenv("PRISM_LOG_LEVEL", raising=False)
    return tmp_path / "results" / "diagnostics"


def records(folder):
    return [
        row
        for path in folder.rglob("*.log")
        for row in json.loads("[" + path.read_text().replace("}\n{", "},\n{") + "]")
    ]


def test_worker_errors_exclude_payload(folder, tmp_path):
    handlers = logging.getLogger().handlers.copy()
    events = Events(tmp_path / "events.jsonl")
    with pytest.raises(ValueError, match="secret"):
        with diagnostics.session("score"):
            diagnostics.log.error("secret")
            with ThreadPoolExecutor(2) as pool:
                list(
                    pool.map(
                        lambda i: events.emit("done", infra=True, candidate="secret"), range(10)
                    )
                )
            raise ValueError("secret")
    assert logging.getLogger().handlers == handlers
    rows = records(folder)
    assert len(rows) == 12
    assert "secret" not in json.dumps(rows)
    assert rows[-1]["error_type"] == "ValueError"
    assert len((tmp_path / "events.jsonl").read_text().splitlines()) == 10
    diagnostics.log.warning("interrupted")
    assert records(folder) == rows


def test_disabled_keeps_events(folder, tmp_path, monkeypatch):
    from harness import settings
    from harness.schemas.logging import LoggingSettings

    monkeypatch.setattr(
        settings, "logging_settings", lambda: LoggingSettings(enabled=False, level="DEBUG")
    )
    path = tmp_path / "test.jsonl"
    with diagnostics.session("run"):
        Events(path).emit("pair_done", success=False)
    assert not folder.exists()
    assert json.loads(path.read_text())["event"] == "pair_done"


def test_level_and_command_json(folder, monkeypatch, capsys):
    monkeypatch.setenv("PRISM_LOG_LEVEL", "debug")
    args = ["run", "--mock", "--tasks", "P1-1-001", "--score", "later", "--json"]
    assert main(args + ["--dry-run"]) == 0
    assert not folder.exists()
    capsys.readouterr()
    assert main(args + ["--yes"]) == 0
    key = json.loads(capsys.readouterr().out)["id"]
    rows = records(folder)
    assert any(r.get("run_id") == key for r in rows)
    assert rows[-1]["event"] == "session_closed"
    assert (folder / key / "generation.log").exists()
    assert {r.get("run_id") for r in rows} == {key}
    assert {"attempt_finished", "run_summary"} <= {r["event"] for r in rows}
    assert len(list(folder.iterdir())) == 1
    assert main(["resume", key, "--yes", "--json"]) == 0
    capsys.readouterr()
    assert (folder / key / "resume.log").exists()
    from harness.experiments.registry import find

    summary = find(key)
    assert summary.is_relative_to(folder.parent)
    summary.write_text("{")
    assert (
        main(["logs", key, "--diagnostics", "--level", "info", "--component", "runtime", "--json"])
        == 0
    )
    output = capsys.readouterr().out
    assert '\n  "events": [' in output
    rows = json.loads(output)["events"]
    assert {row["command"] for row in rows} == {"run", "resume"}
    assert all(
        r["run_id"] == key and r["component"] == "runtime" and r["level"] != "DEBUG" for r in rows
    )
    assert main(["logs", key, "--level", "warning", "--json"]) == 2
    assert "--diagnostics" in json.loads(capsys.readouterr().out)["error"]


def test_closed_split_no_fallback(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PRISM_HOLDOUT_ROOT", str(tmp_path))
    with holdout.session("holdout"):
        with diagnostics.session("check"):
            pass
    folder = tmp_path / "runs" / "holdout" / "results" / "diagnostics"
    assert records(folder)[0]["split"] == "holdout"
    other = tmp_path / "elsewhere"
    other.mkdir()
    with holdout.session("all"):
        base = holdout.storage() / "results"
        base.mkdir(parents=True, exist_ok=True)
        (base / "diagnostics").symlink_to(other, target_is_directory=True)
        with diagnostics.session("score"):
            pass
    assert not list(other.iterdir())
    assert "недоступна" in capsys.readouterr().err


def test_filter_and_invalid_level(folder, monkeypatch):
    monkeypatch.setenv("PRISM_LOG_LEVEL", "WARNING")
    with diagnostics.session("check"):
        diagnostics.log.debug("check_packages")
    assert not folder.exists()
    monkeypatch.setenv("PRISM_LOG_LEVEL", "BAD")
    with pytest.raises(ValueError, match="level"):
        with diagnostics.session("check"):
            pytest.fail("invalid configuration")


def test_rotate_cleanup_and_follow(tmp_path):
    import os

    from harness.schemas.logging import FilePolicy
    from harness.utils.diagnostic_files import Segments, cleanup, read_records

    files = Segments(tmp_path, FilePolicy())
    files.limit = 1
    offsets = {}

    def read():
        return read_records(tmp_path, "a" * 10, offsets, "WARNING", "cache")

    row = {"run_id": "a" * 10, "component": "cache", "level": "WARNING", "event": "cache_invalid"}
    files.append(row)
    old = files.path
    assert len(read()) == 1
    files.append({**row, "level": "DEBUG"})
    files.append(row)
    assert len(read()) == 1 and not read()
    assert files.path != old
    other = old.parent / "notes.jsonl"
    other.write_text("unchanged")
    for path in (old, other):
        os.utime(path, (1, 1))
    cleanup(old.parent, 30)
    assert not old.exists() and files.path.exists() and other.exists()


def test_retry_context_and_privacy(folder, monkeypatch):
    from harness.generate.adapters.retry import with_retry
    from harness.generate.types import LLMResult

    monkeypatch.setenv("PRISM_LOG_LEVEL", "DEBUG")
    answers = iter(
        [LLMResult.failure("HTTP 429: SECRET"), LLMResult(success=True, content="SECRET")]
    )
    with diagnostics.session("run"):
        diagnostics.bind(run_id="a" * 10)
        with diagnostics.scope(task_id="P1-1-003", model_id="model", provider="openrouter"):
            diagnostics.attempt(2)
            with_retry(lambda: next(answers), sleep=lambda _: None)
        diagnostics.log.debug("cache_hit")
    rows = records(folder)
    retry = next(row for row in rows if row["event"] == "request_retry")
    assert retry["http_status"] == 429 and retry["attempt"] == 2
    assert retry["task_id"] == "P1-1-003" and retry["provider"] == "openrouter"
    assert "SECRET" not in json.dumps(rows)
    assert all(row["event"] != "cache_hit" for row in rows)


def test_closed_context_hides_ids(tmp_path, monkeypatch):
    monkeypatch.setenv("PRISM_HOLDOUT_ROOT", str(tmp_path))
    with holdout.session("all"), diagnostics.session("run"):
        with diagnostics.scope(task_id="P1-1-003", model_id="model", provider="openrouter"):
            diagnostics.log.error("request_failed")
    rows = records(tmp_path / "runs" / "all" / "results" / "diagnostics")
    assert rows and all(not {"task_id", "model_id", "provider"}.intersection(row) for row in rows)


def test_read_old_session_without_modifying_it(folder, tmp_path):
    from harness.utils.diagnostic_files import read_records

    folder.mkdir(parents=True)
    path = folder / "20261219T210548Z-run-8d2d9e21b659.jsonl"
    rows = [
        {"level": "INFO", "event": "command_started"},
        {"level": "INFO", "event": "run_ready", "run_id": "abcdef1234"},
        {"level": "DEBUG", "event": "session_closed"},
    ]
    original = "".join(json.dumps(row) + "\n" for row in rows)
    path.write_text(original)
    offsets = {}
    assert not read_records(tmp_path, "1111111111", {})
    assert len(read_records(tmp_path, "abcdef1234", offsets, "INFO")) == 2
    assert not read_records(tmp_path, "abcdef1234", offsets)
    assert path.read_text() == original


def test_shared_pretty_files(folder, tmp_path):
    from harness.schemas.logging import FilePolicy
    from harness.utils.diagnostic_files import Segments, read_records

    key = "a" * 10

    def write(i):
        files = Segments(tmp_path, FilePolicy())
        files.append(dict(command="run", run_id=key, level="INFO", component="generation", count=i))

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(write, range(16)))
    path = folder / key / "generation.log"
    assert list(folder.rglob("*.log")) == [path]
    assert path.read_text().startswith('{\n  "format"')
    offsets = {}
    entries = read_records(tmp_path, key, offsets)
    assert sorted(e["count"] for e in entries) == list(range(16))
    assert len({e["session"] for e in entries}) == 16
    data = path.read_bytes()
    path.write_bytes(data + data[:-2])
    assert len(read_records(tmp_path, key, offsets)) == 15
    with path.open("ab") as stream:
        stream.write(data[-2:])
    assert len(read_records(tmp_path, key, offsets)) == 1
    assert not read_records(tmp_path, key, offsets)


def test_group_and_legacy(folder, tmp_path):
    from harness.utils.diagnostic_files import read_records

    key = "b" * 10
    for _ in range(2):
        with diagnostics.session("check"):
            diagnostics.log.info("check_finished")
    assert len(records(folder / "system")) == 4
    assert len(list((folder / "system").iterdir())) == 1
    with diagnostics.session("run"):
        diagnostics.bind(run_id=key)
        diagnostics.log.info("score_batch_saved")
    assert (folder / key / "scoring.log").exists()
    archive = folder / "legacy"
    archive.mkdir()
    path = archive / "prism-20261219T211245527878Z-35a0bc7563f4-000001.jsonl"
    path.write_text(
        json.dumps(dict(format="prism.diagnostics.v1", run_id=key, level="INFO", event="old"))
        + "\n"
    )
    assert {e["event"] for e in read_records(tmp_path, key, {})} == {
        "old",
        "command_started",
        "score_batch_saved",
    }
    with pytest.raises(ValueError):
        read_records(tmp_path, "../outside", {})
