"""Одна матрица L1 для терминала, Markdown и статической сборки."""

import json
from types import SimpleNamespace

import pytest

from harness.cli.reports import leaderboard_table
from harness.report.leaderboard_md import render_overall
from harness.report.web import legacy_tables, pilot_tables
from harness.stats.leaderboard import ranked_models, stability
from harness.utils.json_io import write_json_atomic


def attempt(q, o=None):
    return {
        "scores": dict(S=10, M=10 if q == 10 else 0, O=o, P=None, Q=q),
        "detail": {"coverage": {"measured": 2 + int(o is not None), "applicable": 3}},
    }


def group(tid, runs):
    return dict(task_id=tid, model_id="test", model_name="Test", runs=runs)


def test_one_three_and_missing_runs(tmp_path):
    groups = [
        group("A1", [attempt(10, 10), attempt(3), attempt(0)]),
        group("A2", [attempt(7)]),
        group("A3", [attempt(None)]),
    ]
    result = {"tasks": groups}
    name, scores, count = ranked_models(result)[0]
    assert (name, count, scores["Q"], scores["O"], scores["P"]) == ("Test", 4, 5, 10, None)
    table = leaderboard_table(result)
    assert list(table.columns[6].cells) == ["5.00"]
    assert "5.00" in render_overall(result, "A")
    for cat, tasks in (("A", groups), ("B", [group("B1", [attempt(10)])])):
        exp = f"experiment_{cat}_example"
        write_json_atomic(tmp_path / f"{exp}_auto_l1.json", dict(experiment_id=exp, tasks=tasks))
    data = legacy_tables(tmp_path, "legacy")
    row = data["A"]["summary"][name]
    assert (row["Q"], row["O"], row["oN"], row["attempts"]) == (5, 10, 1, 5)
    assert data["overall"][name] == 6


def test_pilot_counts_real_successes_and_all_pairs():
    matrix = {
        "m": [
            dict(id="open", runs=[attempt(10), attempt(8), attempt(10)]),
            dict(id="H1", runs=[attempt(0)]),
            dict(id="H2", runs=[attempt(10)]),
        ]
    }
    data = pilot_tables(matrix, [dict(slug="m", outcomes=dict(solved=3, wrong=2))], ["open"])
    model = data["models"][0]
    assert model["scores"][-1] == 7.6
    assert (model["passed"], model["attempts"]) == (3, 5)
    assert model["tasks"] == [1, 1, 1]
    assert model["paired"] == [0, 1, 0] and model["pairs"] == 1
    assert model["spread"] == pytest.approx(4 / 3)
    assert set(data["catalog"]) == {"open"}
    assert data["catalog"]["open"]["models"]["m"] == data["cells"]["m"][0]
    assert data["cells"]["m"][0]["Q"] == pytest.approx(28 / 3)
    assert stability([matrix["m"][1]])["spread"] is None


def test_display_rounding_same_in_all_reports():
    runs = [attempt(9.47), attempt(9.48)]
    result = {"tasks": [group("A1", runs)]}
    assert list(leaderboard_table(result).columns[6].cells) == ["9.48"]
    assert "9.48" in render_overall(result, "A")
    data = pilot_tables(
        {"m": [dict(id="t", runs=runs)]}, [dict(slug="m", outcomes=dict(wrong=2))], ["t"]
    )
    assert data["models"][0]["scores"][-1] == 9.48


def test_failed_serialization_preserves_previous_file(tmp_path):
    path = tmp_path / "result.json"
    write_json_atomic(path, {"old": True})
    with pytest.raises(TypeError):
        write_json_atomic(path, {"bad": object()})
    assert json.loads(path.read_text()) == {"old": True}
    assert list(tmp_path.iterdir()) == [path]


def test_coverage_counts_applicable_axes_including_failed_attempt():
    from harness.stats.leaderboard import summarize_runs

    measured = attempt(10, 10)
    failed = dict(
        scores=dict.fromkeys("SMOPQ"), detail={"coverage": {"measured": 0, "applicable": 4}}
    )
    row = summarize_runs([measured, failed])
    assert row["scores"]["Q"] == 10
    assert (row["axes_done"], row["axes_total"]) == (3, 7)
    assert row["coverage"] == pytest.approx(3 / 7)
    assert stability([group("B1", [measured, failed])])["pairs"] == 0


def test_pilot_coverage_distinguishes_unmeasured_from_inapplicable():
    tasks = [dict(id="json", runs=[attempt(10), attempt(10)]), dict(id="other", runs=[attempt(8)])]
    metadata = [dict(slug="m", outcomes=dict(solved=2, wrong=1))]
    row = pilot_tables({"m": tasks}, metadata, ["json"], without_o={"json"})["models"][0]
    assert row["applicable"] == [3, 3, 1, 3, 3]
    assert (row["axesDone"], row["axesTotal"]) == (6, 10)
    tasks[0]["runs"][0]["scores"]["O"] = 10
    with pytest.raises(ValueError, match="неприменимая"):
        pilot_tables({"m": tasks}, metadata, ["json"], without_o={"json"})


def test_same_task_on_two_channels_has_one_weight_in_profiles():
    from harness.stats.summary import model_stats
    from harness.stats.tags import tag_profile

    groups = [group("A1", [attempt(0)]), group("A1", [attempt(10)]), group("A2", [attempt(10)])]
    groups[1]["model_id"] = "another"
    result = {"tasks": groups}
    (row,) = model_stats(result)
    assert row.n_tasks == row.q.n == 2
    assert row.q.mean == 7.5
    assert row.rating_margin is None
    assert ranked_models(result)[0][1]["Q"] == pytest.approx(20 / 3)
    assert "6.67" in render_overall(result, "A")
    tasks = dict.fromkeys(["A1", "A2"], SimpleNamespace(tags={"skill": ["text"]}))
    profile = tag_profile(groups, tasks)["skill"]["text"]
    assert (profile["M"], profile["n"]) == (7.5, 2)


def test_rank_before_rounding_in_web_and_cli(tmp_path):
    groups = []
    for name, scores in [("Lower", [9.47, 9.48, 9.48]), ("Higher", [9.48])]:
        groups.append(dict(group("A1", [attempt(q) for q in scores]), model_name=name))
    assert ranked_models({"tasks": groups})[0][0] == "Higher"
    for cat in "AB":
        exp = f"experiment_{cat}_example"
        write_json_atomic(tmp_path / f"{exp}_auto_l1.json", dict(experiment_id=exp, tasks=groups))
    tables = legacy_tables(tmp_path, "legacy")
    for cat in "AB":
        rows = tables[cat]["summary"]
        assert rows["Higher"]["Q"] == rows["Lower"]["Q"] == 9.48
        assert rows["Higher"]["rank"] == 1
    assert tables["ranks"] == {"Higher": 1, "Lower": 2}


def test_chart_uses_recorded_coverage():
    from harness.report.charts import _axes_seen

    a, b = attempt(10), attempt(10, 10)
    b["detail"]["coverage"]["applicable"] = 4
    _, metrics, _ = ranked_models({"tasks": [group("B1", [a]), group("B2", [b])]})[0]
    assert _axes_seen(metrics) == (5, 7)


def test_summary_ranks_by_attempt_q_not_solved_share(tmp_path, monkeypatch):
    from harness.report import leaderboard_md as boards

    monkeypatch.setattr(boards, "AUTO", tmp_path)
    monkeypatch.setattr(boards, "_load", lambda category: results[category])
    results = {}
    for category in "AB":
        exp = f"experiment_{category}_example"
        groups = [
            dict(group(category + "1", [attempt(10), attempt(0)]), model_name="More passes"),
            dict(group(category + "1", [attempt(9)]), model_name="Higher Q"),
        ]
        if category == "A":
            groups.append(dict(group("A2", [attempt(8)]), model_name="Only A"))
        results[category] = dict(experiment_id=exp, tasks=groups)
        write_json_atomic(tmp_path / f"{exp}_auto_l1.json", results[category])
    ranks = legacy_tables(tmp_path, "legacy")["ranks"]
    assert ranks == {"Higher Q": 1, "Only A": 2, "More passes": 3}
    summary = boards.render_summary()
    for name, rank in ranks.items():
        assert f"| {rank} | {name}" in summary.replace("**", "")
    assert "50%" in summary and "_не измерялось_" in summary


def test_archive_web_paths():
    from harness import PRISM
    from harness.experiments import registry
    from harness.report.web import legacy_tables

    root = PRISM / "results"
    legacy = "prism-1.0-0626"
    tables = legacy_tables(root / "auto", legacy)
    for category in "AB":
        source = root / tables[category]["generation"]
        assert source.parent == root / "archive" / legacy
        assert registry.read(source)["experiment_name"] == tables[category]["exp"]
