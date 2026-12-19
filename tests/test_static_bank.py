"""Проверка платформенных пакетов без запуска 1С и без зависимости от PRISM-1.1."""

import pytest

from harness.bank.fixtures import check_fixtures
from harness.bank.tasks import load_tasks
from harness.bank.validation import validate_platform_package
from harness.execute.onec.perf_run import scale_fixtures


def test_background_keeps_fixed_input():
    template = {"register": "balance", "registrar": "doc", "record": {"item": "$unit"}}
    grow = {
        "fixed": {"size": 1, "grow": {"catalog": {"name": "product"}, "name_prefix": "Useful"}},
        "catalog": {"name": "product"},
        "accumulation": template,
        "extra_movements": [template],
        "information": {"register": "rules", "record": {"price": "$index"}},
    }
    data = scale_fixtures({}, 3, grow)
    assert len(data["catalogs"]["product"]) == 4
    assert data["catalogs"]["product"][0]["ref"] == "Useful1"
    assert len(data["register_records"]["balance"]["records"]) == 6
    assert [r["price"] for r in data["info_records"]["rules"]] == [1, 2, 3]


@pytest.mark.parametrize(
    "grow", [{"catlog": {"name": "item"}}, {"fixed": {}}, {"fixed": {"size": -1, "grow": {}}}]
)
def test_invalid_growth_is_not_silently_ignored(grow):
    with pytest.raises(ValueError, match="grow"):
        scale_fixtures({}, 1, grow)


def test_all_legacy_platform_packages_are_valid():
    tasks = load_tasks(release="prism-1.0-0626", category="B")
    assert tasks
    for task in tasks:
        assert validate_platform_package(task) == [], task.id


@pytest.mark.parametrize("field", ["owner", "parent"])
def test_reference_must_have_expected_catalog(field):
    spec = {"catalogs": {"A": {}, "B": {}, "C": {"owners": ["A"]}}}
    fx = {
        "catalogs": {
            "B": [{"ref": "b", "Наименование": "B"}],
            "C": [{"ref": "c", "Наименование": "C", field: "b"}],
        }
    }
    with pytest.raises(ValueError, match=field):
        check_fixtures(spec, fx)


def test_wrong_characteristic_plan():
    spec = {
        "chart_of_characteristic_types": {"Other": {}},
        "charts_of_accounts": {"Main": {"ext_dimension_types": "Allowed"}},
    }
    fx = {
        "characteristics": {"Other": [{"ref": "kind", "Наименование": "Kind"}]},
        "accounts": {"Main": [{"ref": "account", "Код": "1", "subconto": ["kind"]}]},
    }
    with pytest.raises(ValueError, match="subconto"):
        check_fixtures(spec, fx)


@pytest.mark.parametrize("error", ["unknown", "duplicate", "broken"])
def test_validation_rejects_bad_fixture_before_generation(error):
    spec = {"catalogs": {"Items": {"attributes": {"Unit": {"type": "СправочникСсылка.Units"}}}}}
    row = {"ref": "first", "Наименование": "Item"}
    rows = [row]
    if error == "unknown":
        row["typo"] = 1
    elif error == "duplicate":
        rows.append(row.copy())
    else:
        row["Unit"] = "missing"
    with pytest.raises(ValueError, match="catalogs.Items"):
        check_fixtures(spec, {"catalogs": {"Items": rows}})


def test_static_failure_stops_execution(tmp_path, monkeypatch):
    from harness.evaluation import check

    task = load_tasks(release="prism-1.0-0626", category="B")[0]
    task.dir = tmp_path
    monkeypatch.setattr(check, "load_tasks", lambda **kwargs: [task])
    monkeypatch.setattr(check, "_check_canonicals", lambda *a, **kw: pytest.fail("execution"))
    sections, ok = check.run_checks()
    assert not ok
    assert any("fixtures.yaml" in msg for _, msg in sections[-1]["items"])


def test_static_cli_selection(capsys):
    from harness import cli

    assert cli.main(["check", "--release", "prism-1.0-0626", "--static", "--task", "B15"]) == 0
    text = capsys.readouterr().out
    assert "B15" in text and "B16" not in text
    assert cli.main(["check", "--static", "--task", "unknown"]) == 1
