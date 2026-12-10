"""Автовыбор файлов строго внутри одного выпуска."""

import json
import os

import pytest

from harness.evaluation.results import latest_auto, latest_experiment


@pytest.mark.parametrize("auto", [False, True])
def test_select_release_before_mock_fallback(tmp_path, auto):
    latest = latest_auto if auto else latest_experiment

    def write(index, model, release=None, runs=True):
        name = f"experiment_B_{index}"
        path = tmp_path / (name + ("_auto_l1.json" if auto else ".json"))
        record = {
            ("experiment_id" if auto else "experiment_name"): name,
            ("tasks" if auto else "task_results"): [
                {"model_id": model, "runs": [{"run_index": 0}] if runs else []}
            ],
        }
        if release:
            record["release"] = release
        path.write_text(json.dumps(record))
        os.utime(path, (index, index))
        return path

    old = write(1, "model")
    demo = write(2, "mock/echo", "new")
    write(3, "unused", "new", runs=False)
    assert latest(tmp_path, "B", "new", "old") == demo
    real = write(4, "model", "new")
    write(5, "mock/echo", "new")
    write(6, "broken", "new").write_text("{")
    write(7, "broken", "new").write_text("null")
    assert latest(tmp_path, "B", "old", "old") == old
    assert latest(tmp_path, "B", "new", "old") == real
    assert latest(tmp_path, "B", "missing", "old") is None
    assert latest(tmp_path, "A", "new", "old") is None
    real.unlink()
    demo.unlink()
    assert latest(tmp_path, "B", "new", "old").name.startswith("experiment_B_5")


def test_auto_uses_rescore_time_then_name(tmp_path):
    for suffix in ("1", "2", "3"):
        path = tmp_path / f"experiment_B_{suffix}_auto_l1.json"
        path.write_text(json.dumps({"release": "r", "tasks": [{"model_id": "test", "runs": [{}]}]}))
        stamp = 1 if suffix == "3" else 2
        os.utime(path, (stamp, stamp))
    assert latest_auto(tmp_path, None, "r", "legacy").name == "experiment_B_2_auto_l1.json"


@pytest.mark.parametrize("auto", [False, True])
def test_latest_respects_split_and_category(tmp_path, auto):
    latest = latest_auto if auto else latest_experiment
    paths = []
    for i, (audit, category) in enumerate(
        [
            ({}, "B"),
            (dict(split="holdout"), "B"),
            (dict(split="all"), "B"),
            (dict(split="open"), "A"),
            ("broken", "B"),
        ]
    ):
        path = tmp_path / (f"experiment_B_{i}" + ("_auto_l1.json" if auto else ".json"))
        path.write_text(
            json.dumps(
                {
                    "release": "r",
                    "category": category,
                    "audit": audit,
                    ("tasks" if auto else "task_results"): [{"model_id": "model", "runs": [{}]}],
                }
            )
        )
        os.utime(path, (i, i))
        paths.append(path)
    assert latest(tmp_path, "B", "r", "old") == paths[0]
    assert latest(tmp_path, "B", "r", "old", split="holdout") == paths[1]
    assert latest(tmp_path, "B", "r", "old", split="all") == paths[2]
