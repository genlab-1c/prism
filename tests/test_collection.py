"""Достройка на изолированном банке, без API, Docker и реальных результатов."""

import json
import os
import shutil
import subprocess
import sys

import pytest
import yaml

from harness import PRISM
from harness.generate.runner.extension import pin_inputs


def test_pinned_inputs_are_append_only(tmp_path):
    data = {"version": 1, "settings": "a", "tasks": {"one": "1"}}
    pin_inputs(tmp_path, "bank", data)
    pin_inputs(tmp_path, "bank", {**data, "tasks": {"one": "1", "two": "2"}})
    for change in (data, {**data, "settings": "b"}, {**data, "tasks": {"one": "3"}}):
        with pytest.raises(ValueError):
            pin_inputs(tmp_path, "bank", change)


def test_extend_preserves_answers(tmp_path):
    for name in (
        "config",
        "editions",
        "environments",
        "generation",
        "metrics",
        "releases",
        "harness",
    ):
        shutil.copytree(PRISM / name, tmp_path / name, ignore=shutil.ignore_patterns("__pycache__"))
    manifest = tmp_path / "releases/prism-1.1-1226.yaml"
    data = yaml.safe_load(manifest.read_text())
    first, second = data["tasks"][:2]
    for folder in (first, second):
        shutil.copytree(PRISM / folder, tmp_path / folder)
    family = "tasks/prism-1/family.yaml"
    shutil.copyfile(PRISM / family, tmp_path / family)
    data.update(status="collecting", opened_at=None, closed_at=None, tasks=[first])
    data.pop("integrity", None)
    manifest.write_text(yaml.safe_dump(data))

    def cli(*args, error=False):
        result = subprocess.run(  # noqa: S603 — текущий Python и фиксированные аргументы теста
            [
                sys.executable,
                "-c",
                "from harness.cli import main; raise SystemExit(main())",
                *args,
                "--json",
            ],
            cwd=tmp_path,
            env={**os.environ, "PYTHONPATH": str(tmp_path)},
            capture_output=True,
            text=True,
        )
        if error:
            assert result.returncode != 0, result.stdout
            return result.stdout + result.stderr
        assert result.returncode == 0, result.stdout + result.stderr
        return json.loads(result.stdout)

    def summary(run):
        name = run["experiment"]
        return tmp_path / "results/runs" / data["id"] / name / (name + ".json")

    old = cli("run", "--mock", "--score", "later", "--yes")
    original = summary(old).read_bytes()
    data["tasks"].append(second)
    manifest.write_text(yaml.safe_dump(data))
    cli("resume", old["id"], "--yes", error=True)
    args = ("resume", old["id"], "--extend")
    preview = cli(*args, "--dry-run")
    assert (preview["reused_attempts"], preview["new_attempts"]) == (2, 2)
    assert not (summary(old).parent / "extension.json").exists()
    schema = tmp_path / first / "config_spec.yaml"
    before = schema.read_bytes()
    schema.write_bytes(before + b"\n# changed\n")
    assert "входы" in cli(*args, "--yes", error=True)
    schema.write_bytes(before)
    new = cli(*args, "--yes")
    assert summary(old).read_bytes() == original
    assert new["generation"]["completed"] == 4
    record = json.loads(summary(new).read_bytes())
    assert json.loads(original)["task_results"][0] in record["task_results"]
    assert record["audit"]["parent"]["experiment"] == old["experiment"]
    assert "продолжение" in cli(*args, "--yes", error=True)
    fixtures = tmp_path / first / "fixtures.yaml"
    fixtures.write_bytes(fixtures.read_bytes() + b"\n# changed\n")
    preview = cli("resume", new["id"], "--extend", "--dry-run")
    assert (preview["reused_attempts"], preview["new_attempts"]) == (4, 0)
