from harness.cli import app


def test_cli_arguments_still_available():
    args = app.build_parser().parse_args(
        "generate --category B --models gemini38_or --tasks B1 --runs 3 --dry-run".split()
    )
    assert args.models == ["gemini38_or"] and args.tasks == ["B1"]
    assert args.runs == 3 and args.dry_run


def test_cli_without_interactive_client(monkeypatch, capsys):
    import sys

    for name in ("tui", "textual"):
        monkeypatch.setitem(sys.modules, name, None)
    assert app.main([]) == 0
    assert "prism tasks" in capsys.readouterr().out
    assert app.main(["releases"]) == 0
    assert "PRISM-1.0" in capsys.readouterr().out
    assert app.main(["leaderboard", "--release", "prism-1.0-0626", "--json"]) == 0
    assert "boards" in capsys.readouterr().out


def test_quickstart_layout(monkeypatch):
    from io import StringIO
    from types import SimpleNamespace

    from rich.console import Console

    from harness.bank import releases
    from harness.cli import quickstart, ui

    monkeypatch.setenv("PRISM_NO_ANIM", "1")
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setattr(releases, "defaults", lambda: SimpleNamespace(default_release="example"))
    monkeypatch.setattr(
        releases,
        "registered",
        lambda: [
            dict(
                id="example",
                title="PRISM-X",
                month="2027-03",
                status="open",
                tasks=["one"],
                holdout={"count": 2},
            )
        ],
    )
    for width in (40, 60, 80, 120):
        stream = StringIO()
        monkeypatch.setattr(
            ui, "console", Console(width=width, file=stream, force_terminal=True, color_system=None)
        )
        quickstart.print_quickstart()
        text = stream.getvalue()
        assert "● PRISM-X (0327)" in text and "3 задачи" in text
        assert text.count("по умолчанию") == 1
        assert "make setup-all · make test" in text
        assert "prism <команда> --help" in text
        assert ("████" in text) == (width >= 60)
        assert all(len(line) <= width for line in text.splitlines())
