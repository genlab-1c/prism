import json
from types import SimpleNamespace

import pytest

from harness.bank import holdout
from harness.cli.app import main
from harness.evaluation import orchestrate
from harness.execute import runner


def invoke(capsys, *args, code=0):
    assert main([*args, "--json"]) == code
    result = json.loads(capsys.readouterr().out)
    assert result["schema_version"] == 1
    return result


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(holdout, "storage", lambda *a: tmp_path)
    return tmp_path


@pytest.mark.parametrize("mode", ["parallel", "after", "later"])
def test_cycle(isolated, monkeypatch, capsys, mode):
    monkeypatch.setattr(
        runner, "get_runner", lambda: SimpleNamespace(available=lambda: True, name="docker")
    )
    monkeypatch.setattr(orchestrate, "_batch_diagnostics", lambda *a: None)
    monkeypatch.setenv("PRISM_LOG_LEVEL", "DEBUG")
    scored = []

    def candidate(*a):
        scored.append(True)
        return dict(S=10, M=10, O=10, P=None, Q=10), {}

    monkeypatch.setattr(orchestrate, "score_candidate", candidate)
    args = [
        "run",
        "--release",
        "prism-1.0-0626",
        "--category",
        "A",
        "--mock",
        "--tasks",
        "A1",
        "A2",
        "--score",
        mode,
        "--runs",
        "3",
    ]
    assert invoke(capsys, *args, "--dry-run")["attempts"] == 6
    invoke(capsys, *args, code=2)
    assert not list(isolated.iterdir())
    row = invoke(capsys, *args, "--yes")
    key = row["id"]
    assert row["generation"]["completed"] == 6
    assert row["evaluation"]["completed"] == (0 if mode == "later" else 6)
    assert invoke(capsys, "experiments")["experiments"][0]["id"] == key
    assert invoke(capsys, "logs", key)["events"]
    assert invoke(capsys, "resume", key, "--score", "after", "--yes")["status"] == "completed"
    assert len(scored) == 6
    logs = invoke(capsys, "logs", key, "--diagnostics", "--component", "scoring")
    missing = [row for row in logs["events"] if row["event"] == "missing_axis"]
    assert {(r["task_id"], r["attempt"]) for r in missing} == {
        (t, i) for t in ("A1", "A2") for i in (1, 2, 3)
    }
    assert len(invoke(capsys, "results", key)["attempts"]) == 6
    assert not invoke(capsys, "errors", key)["errors"]
    assert invoke(capsys, "usage", key)["cost_rub"] == 0
    invoke(capsys, "stop", key, code=2)


def test_stop_resume(isolated, monkeypatch, capsys):
    from harness.experiments import registry
    from harness.experiments.lifecycle import Lifecycle, stop

    original = Lifecycle.ready

    def pause(self, pair):
        assert registry.active(self.files.parts)
        stop(self.files.summary)

    monkeypatch.setattr(Lifecycle, "ready", pause)
    first = invoke(
        capsys,
        "run",
        "--mock",
        "--release",
        "prism-1.0-0626",
        "--category",
        "A",
        "--tasks",
        "A1",
        "A2",
        "--score",
        "later",
        "--concurrency",
        "1",  # Остановить после первой пары до старта второй.
        "--yes",
        code=1,
    )
    assert first["generation"]["completed"] == 1
    monkeypatch.setattr(Lifecycle, "ready", original)
    assert first["execution"]["generation_concurrency"] == 1
    last = invoke(
        capsys, "resume", first["id"], "--concurrency", "3", "--score-concurrency", "1", "--yes"
    )
    assert last["execution"] == {
        "generation_concurrency": 3,
        "score_concurrency": 1,
        "score_mode": "later",
    }
    assert invoke(capsys, "status", first["id"])["execution"] == last["execution"]
    assert last["generation"]["completed"] == 2
