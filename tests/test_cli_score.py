"""Проверки выбора эксперимента и пути вывода команды score."""

import json

import pytest

RELEASE = "prism-1.0-0626"


@pytest.mark.parametrize(
    "tasks, expected", [(None, ["A", "B"]), (["B1"], ["B"]), (["A1", "B1"], ["A", "B"])]
)
def test_score_explicit_release_keeps_matching_categories(tmp_path, monkeypatch, tasks, expected):
    from types import SimpleNamespace

    from harness.bank import holdout
    from harness.cli.commands import evaluation

    monkeypatch.setattr(holdout, "storage", lambda *_: tmp_path)

    paths = {cat: tmp_path / f"{cat}.json" for cat in ("A", "B")}
    for cat, path in paths.items():
        path.write_text(json.dumps({"task_results": [{"task_id": cat + "1"}]}))
    seen = []

    def latest(release):
        assert release == RELEASE
        return paths

    monkeypatch.setattr(evaluation.orchestrate, "newest_experiments", latest)
    monkeypatch.setattr(
        evaluation.reports, "score_report", lambda path, *a, **kw: seen.append(path.stem)
    )
    args = SimpleNamespace(
        experiment=None,
        release=RELEASE,
        task=tasks,
        out=None,
        edition="core",
        full=False,
        models=None,
    )
    assert evaluation.cmd_score(args) == 0
    assert seen == expected
    if len(expected) > 1:
        args.out = tmp_path / "common.json"
        with pytest.raises(SystemExit, match="--out"):
            evaluation.cmd_score(args)
        assert seen == expected


def test_output_cannot_replace_input(tmp_path):
    from harness.cli.reports import score_report

    path = tmp_path / "experiment.json"
    path.write_text("{}")
    with pytest.raises(ValueError, match="--out"):
        score_report(path, out_path=path)
    assert path.read_text() == "{}"
