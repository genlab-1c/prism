"""Тесты проверки целостности (harness/evaluation/check.py) и диспетчера CLI (harness/cli/app.py).

run_checks на РЕАЛЬНЫХ контрактах репозитория: ни одного fail (skip допустим —
например, когерентность эталонов без OneScript). Это «прехук» целостности данных.
"""

from __future__ import annotations

import os

import pytest

from harness import cli
from harness.bank import holdout, releases
from harness.evaluation import check

# run_checks/cli check поднимают реальную песочницу (эталоны A в OneScript, B в Docker-1С)
# → медленно. Помечаем модуль slow: `make test-fast` его пропускает, полный `make test` гоняет.
pytestmark = pytest.mark.slow


@pytest.fixture(scope="module", params=list(releases.registered()), ids=lambda m: m["id"])
def bank_check(request):
    """Один настоящий вызов CLI на выпуск. Закрытые пакеты включаем только явно."""
    manifest = request.param
    release = manifest["id"]
    private = (manifest.get("holdout") or {}).get("count", 0)
    full = private and os.getenv("PRISM_TEST_HOLDOUT") == "1"
    args = ["check"]
    # Сохраняем проверку CLI без аргументов и актуальности tasks/README.md.
    if full or release != releases.defaults().default_release:
        args.extend(["--release", release])
    if full:
        args.extend(["--split", "all"])

    run_checks = check.run_checks
    reports = []

    def record(**kwargs):
        assert (kwargs["release"] or releases.defaults().default_release) == release
        assert holdout.current() == ("all" if full else "open")
        result = run_checks(**kwargs)
        reports.append(result)
        return result

    # Модульная фикстура выполняется до изоляции кеша отдельных тестов в conftest.
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PRISM_NO_CACHE", "1")
        patch.setattr(check, "run_checks", record)
        rc = cli.main(args)
    assert len(reports) == 1, f"{release}: вызовов run_checks — {len(reports)}"
    sections, ok = reports[0]
    return sections, ok, rc


def test_run_checks_no_failures(bank_check):
    sections, ok, _ = bank_check
    fails = [(s["title"], text) for s in sections for st, text in s["items"] if st == "fail"]
    assert ok, f"нарушения целостности: {fails}"


def test_run_checks_sections_present(bank_check):
    sections, _, _ = bank_check
    titles = {s["title"] for s in sections}
    assert {
        "Контракты метрики",
        "Контракты заданий",
        "Когерентность эталонов",
        "Инструменты по осям",
    } <= titles


def test_every_item_has_known_status(bank_check):
    sections, _, _ = bank_check
    for s in sections:
        for status, _text in s["items"]:
            assert status in {"ok", "warn", "fail", "skip"}, status


def test_cli_check_returns_zero(bank_check):
    assert bank_check[2] == 0


def test_cli_no_subcommand_shows_quickstart(capsys):
    rc = cli.main([])
    assert rc == 0  # без подкоманды — шпаргалка, а не ошибка argparse
    assert "prism leaderboard" in capsys.readouterr().out
