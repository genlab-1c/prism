"""Контракт команд без платных запросов и настоящих запусков 1С."""

import json
from collections import Counter

import pytest

from harness.bank import holdout
from harness.cli import app
from harness.cli.routing import GROUPS

COMMANDS = [name for _, names in GROUPS for name in names.split()]
RELEASE = "prism-1.1-1226"


def test_help_covers_every_command_once():
    parser = app.build_parser()
    assert Counter(COMMANDS) == Counter(parser.commands.choices.keys())
    help_text = parser.format_help()
    for title, _ in GROUPS:
        assert title in help_text
    for name in COMMANDS:
        assert help_text.count(f"\n  {name:<14}") == 1


@pytest.mark.parametrize("name", COMMANDS)
def test_route_and_help(name, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(holdout, "storage", lambda *_: tmp_path)
    parser = app.build_parser()
    sub = parser.commands.choices[name]
    assert callable(sub.get_default("func"))
    with pytest.raises(SystemExit) as exc:
        parser.parse_args([name, "--help"])
    assert exc.value.code == 0 and f"prism {name}" in capsys.readouterr().out
    extra = {
        "run": ["--category", "B"],
        "generate": ["--category", "B"],
        "holdout": ["status", "--release", RELEASE],
        "ping": ["--models", "key"],
        "publish": ["--dry-run", "--experiment", "file"],
    }.get(
        name,
        ["id"]
        if name in {"rebuild", "results", "logs", "usage", "errors", "stop", "resume"}
        else [],
    )
    args = [name, *extra]
    # Перехват до исполнения, включая ping, publish и holdout.
    monkeypatch.setattr(app, "build_parser", lambda: parser)
    sub.set_defaults(func=lambda a: (a.command, getattr(a, "json", False)))
    assert app.main(args) == (name, False)
    if "--json" in sub._option_string_actions:
        assert app.main([*args, "--json"]) == (name, True)


@pytest.mark.parametrize(
    "command",
    [
        "run --mock --ye",
        "run --mock --resume id",
        "run --runs 1 --runs=3",
        "run --tasks A1 --task A2",
        "generate --models",
        "generate --tasks",
        "run --tasks A1 A1",
        "run --models a a",
        "score --models",
        "check --tasks",
        "score --concurrency 0",
        "run --score-concurrency -1",
        "run --runs 0",
        "ping",
        "ping --models",
        "publish --experiment x --w",
        "submit --ap",
        "check --static --controls",
        "docs --catalog --all",
        "run --j",
    ],
)
def test_ambiguous_options_rejected(command):
    with pytest.raises(SystemExit) as exc:
        app.build_parser().parse_args(command.split())
    assert exc.value.code == 2


@pytest.mark.parametrize("name", ["generate", "run", "check", "score"])
def test_task_filter_compatibility(name):
    parser = app.build_parser()
    assert parser.parse_args([name, "--task", "A1"]) == parser.parse_args([name, "--tasks", "A1"])


@pytest.mark.parametrize("command", ["generate", "run"])
@pytest.mark.parametrize("mock", [True, False])
def test_preview_is_read_only(command, mock, tmp_path, monkeypatch, capsys):
    from harness.cli.commands import experiments

    monkeypatch.setattr(holdout, "storage", lambda *_: tmp_path)
    monkeypatch.setattr(experiments, "execute", lambda *_: pytest.fail("запущен эксперимент"))
    args = [command, "--tasks", "P1-1-001", "--runs", "2", "--dry-run"]
    if mock:
        args.append("--mock")
    else:
        args.extend(["--models", "deepseek-v4-flash@openrouter"])
    assert app.main(args) == 0
    assert "План" in capsys.readouterr().out
    assert app.main([*args, "--json"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["plan"]["release"] == RELEASE
    assert plan["plan"]["category"] == "B"
    assert plan["attempts"] == 2 * plan["pairs"] > 0
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("command", ["generate", "run"])
def test_paid_run_requires_explicit_confirmation(command, monkeypatch, capsys):
    from harness.cli.commands import experiments
    from harness.generate.config import load_generation

    monkeypatch.setattr(experiments, "execute", lambda *_: pytest.fail("запущен эксперимент"))
    key = next(iter(load_generation().models))
    args = [command, "--tasks", "P1-1-001", "--json"]
    for extra, expected in [(["--yes"], "--models"), (["--models", key], "--yes")]:
        assert app.main([*args, *extra]) == 2
        assert expected in json.loads(capsys.readouterr().out)["error"]


@pytest.mark.parametrize(
    "args",
    [
        "releases bogus",
        "experiments --release bogus",
        "status --release bogus",
        "run --release prism-1.1-1226 --category A --mock --dry-run",
        "generate --mock --category A --models x --dry-run",
    ],
)
def test_errors_have_same_exit_code(args, capsys):
    with pytest.raises(SystemExit) as exc:
        app.main(args.split())
    assert exc.value.code == 2
    capsys.readouterr()
    assert app.main([*args.split(), "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["ok"] is False


def test_release_selection_in_json(capsys):
    assert app.main(["releases", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["default_release"] == RELEASE
    assert RELEASE in {row["id"] for row in data["releases"]}
    assert app.main(["tasks", "--release", "prism-1.0-0626", "--json"]) == 0
    assert "A1" in {row["id"] for row in json.loads(capsys.readouterr().out)["tasks"]}


def test_task_list_does_not_update_catalog(monkeypatch, capsys):
    from harness.report import catalog

    calls = []
    monkeypatch.setattr(catalog, "write", lambda: calls.append(1))
    for args in (["tasks"], ["tasks", "--json"]):
        assert app.main(args) == 0
        assert "P1-1-001" in capsys.readouterr().out
    assert not calls
    assert app.main(["docs", "--catalog"]) == 0
    assert calls == [1]


def test_demo_generation_can_be_followed_and_resumed(tmp_path, monkeypatch, capsys):
    from harness.cli.commands import experiments

    monkeypatch.setattr(holdout, "storage", lambda *_: tmp_path)
    assert app.main(["generate", "--mock", "--tasks", "P1-1-001", "--runs", "2"]) == 0
    capsys.readouterr()
    assert app.main(["status", "--json"]) == 0
    state = json.loads(capsys.readouterr().out)
    assert state["generation"]["completed"] == 2
    assert state["managed"]
    monkeypatch.setattr(experiments, "sleep", lambda *_: pytest.fail("лишнее ожидание"))
    assert app.main(["logs", state["id"], "--follow", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["events"]
    assert app.main(["resume", state["id"], "--yes", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["id"] == state["id"]


def test_open_boards_match_both_formats(monkeypatch, tmp_path, capsys):
    from harness.stats import boards

    pilot = tmp_path / "results" / "auto" / RELEASE / "pilot_summary.json"
    pilot.parent.mkdir(parents=True)
    pilot.write_text(
        json.dumps(
            dict(
                release=RELEASE,
                task_count=20,
                models=[
                    dict(
                        name="Pilot",
                        scores=[10, 10, 10, 10, 10],
                        axes_done=4,
                        axes_total=4,
                        attempts=1,
                    )
                ],
            )
        )
    )
    auto = tmp_path / "experiment_B_test_auto_l1.json"
    auto.write_text(
        json.dumps(
            dict(
                release=RELEASE,
                experiment_id="experiment_B_test",
                leaderboard_view="quality",
                tasks=[
                    dict(
                        task_id="P1-1-001",
                        model_name="Local",
                        model_id="local",
                        runs=[dict(run_index=0, scores={"Q": 8})],
                    )
                ],
            )
        )
    )
    monkeypatch.setattr(boards, "PRISM", tmp_path)
    monkeypatch.setattr(boards, "newest_autos", lambda release: [auto])
    args = ["leaderboard", "--release", RELEASE]
    for extra, n in [([], 2), (["--experiment", str(auto)], 1)]:
        assert app.main(args + extra) == 0
        human = capsys.readouterr().out
        assert app.main(args + extra + ["--json"]) == 0
        rows = json.loads(capsys.readouterr().out)["boards"]
        assert len(rows) == n
        for board in rows:
            assert board["name"] in human
            assert board["ranking"][0]["model"] in human


def test_artifacts_match_release_category_and_attempt(monkeypatch, tmp_path, capsys):
    from harness.evaluation import orchestrate

    path = tmp_path / "auto.json"
    path.write_text(
        json.dumps(
            dict(
                release=RELEASE,
                tasks=[
                    dict(
                        task_id="P1-1-001",
                        model_name="Example",
                        runs=[
                            dict(run_index=1, scores={"Q": 7}),
                            dict(run_index=0, scores={"Q": 4}),
                        ],
                    )
                ],
            )
        )
    )

    def latest(category, release):
        assert (category, release) == ("B", RELEASE)
        return path

    monkeypatch.setattr(orchestrate, "newest_auto", latest)
    args = ["artifacts", "--release", RELEASE, "P1-1-001", "Example"]
    with pytest.raises(SystemExit):
        app.main(args)
    assert "--run" in capsys.readouterr().err
    assert app.main([*args, "--run", "2"]) == 1
    assert "7" in capsys.readouterr().out


def test_ping_rejects_mixed_keys_before_any_request(monkeypatch):
    from harness.cli import preflight
    from harness.generate.config import load_generation

    key = next(iter(load_generation().models))
    monkeypatch.setattr(preflight, "ping_models", lambda *_: pytest.fail("живой запрос"))
    with pytest.raises(SystemExit):
        app.main(["ping", "--models", key, "not-a-real-model"])


def test_pilot_without_local_runs(monkeypatch, capsys):
    from harness.stats import boards

    monkeypatch.setattr(boards, "newest_autos", lambda release: [])
    args = ["leaderboard", "--release", RELEASE]
    assert app.main([*args, "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)["boards"]
    assert len(rows) == 1 and rows[0]["pilot"]
    assert app.main(args) == 0
    assert rows[0]["name"] in capsys.readouterr().out


def test_score_json_returns_saved_rows_without_terminal_progress(monkeypatch, tmp_path, capsys):
    from harness.cli import reports

    source = tmp_path / "experiment_A_example.json"
    source.write_text("{}")
    saved = tmp_path / "scores.json"
    record = dict(
        tasks=[
            dict(
                task_id="A1",
                model_name="Example",
                model_id="example",
                runs=[dict(run_index=0, scores={"Q": 5})],
            )
        ]
    )

    def score(path, *args, **kwargs):
        assert path == source and kwargs["machine"]
        saved.write_text(json.dumps(record))
        return saved

    monkeypatch.setattr(reports, "score_report", score)
    assert app.main(["score", "--experiment", str(source), "--full", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["results"][0]["details"] == record["tasks"]
