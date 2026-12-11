"""Проверка одинаковых событий с интерфейсом CLI и без него."""

import ast
import json
from types import SimpleNamespace

from harness import PRISM
from harness.cli.progress.generation import GenerationProgress
from harness.cli.progress.score import ScoreProgress
from harness.evaluation.events import ScoreEvents
from harness.generate.runner.events import GenerationEvents


def test_events_headless_and_with_cli(tmp_path, monkeypatch):
    monkeypatch.setenv("CI", "1")
    journals = []
    for cli in (False, True):
        path = tmp_path / f"{cli}.jsonl"
        view = GenerationProgress(total_pairs=1, total_runs=3) if cli else None
        with GenerationEvents(path, view, 0, 0) as gen:
            gen.pair_start("A1", "task", "m", "model", 3)
            gen.stage("A1", "m", 3, "code")
            gen.tool("A1", "m", "lookup")
            gen.usage("A1", "m", 1, 2, 0)
            gen.run_done("A1", "m", 3, True)
            gen.pair_done("A1", "m", True)
        view = ScoreProgress(1, "demo", "test") if cli else None
        with ScoreEvents(1, path, view) as score:
            score.set_phase("L1")
            score.start(
                dict(
                    fname="a",
                    tr=dict(task_id="A1", model_id="test", model_name="Test", runs=[]),
                    r=dict(run_index=2),
                    task=SimpleNamespace(name="task"),
                )
            )
            score.stage("a", "tests")
            score.axis_done("a", "M", 10, dict(passed=1, total=1))
            score.finish(
                "a",
                dict(
                    scores=dict(S=10, M=10, O=None, P=None, Q=10),
                    detail={"coverage": {"measured": 2, "applicable": 3}},
                ),
            )
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        journals.append([{k: v for k, v in row.items() if k != "at"} for row in rows])
    assert journals[0] == journals[1]
    assert journals[0][-1]["scores"]["Q"] == 10


def test_terminal_dependencies():
    for package in (
        "cli",
        "experiments",
        "bank",
        "score",
        "generate",
        "evaluation",
        "stats",
        "execute",
        "schemas",
        "utils",
        "report",
    ):
        for path in (PRISM / "harness" / package).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.ImportFrom):
                    names = [node.module or ""] + [
                        f"{node.module}.{item.name}" for item in node.names
                    ]
                elif isinstance(node, ast.Import):
                    names = [item.name for item in node.names]
                else:
                    continue
                assert not any(n.split(".")[0] in {"tui", "textual"} for n in names), path
                if package == "cli":
                    continue
                assert not any(
                    n.split(".")[0] == "rich" or n == "harness.cli" or n.startswith("harness.cli.")
                    for n in names
                ), path
