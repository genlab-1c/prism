"""Проверка пакетов до запуска 1С. Изменяем только временные копии."""

from shutil import copytree

import pytest
import yaml

from harness import cli
from harness.bank.tasks import load_tasks
from harness.bank.validation import validate_platform_package
from harness.evaluation import check

RELEASE = "prism-1.1-1226"


@pytest.fixture(scope="module")
def bank():
    return {t.id: t for t in load_tasks(release=RELEASE)}


@pytest.fixture
def package(bank, tmp_path):
    task = bank["P1-1-001"].model_copy(deep=True)
    task.dir = copytree(task.dir, tmp_path / task.dir.name)
    return task


def test_open_and_legacy_packages(bank):
    legacy = load_tasks(release="prism-1.0-0626", category="B")
    assert any(not t.perf for t in legacy)
    assert any(not t.optimization_applicable for t in bank.values())
    for task in [*bank.values(), *legacy]:
        assert validate_platform_package(task) == [], task.id


@pytest.mark.parametrize(
    "name",
    [
        "canonical.bsl",
        "config_spec.yaml",
        "fixtures.yaml",
        "tests.bsl",
        "profiles/main.yaml",
        "profiles/main_baseline.bsl",
        "profiles/rows.yaml",
        "profiles/rows_baseline.bsl",
    ],
)
def test_missing_file(package, name):
    (package.dir / name).unlink()
    assert name in " ".join(validate_platform_package(package))


def test_unlisted_profile_is_diagnostic(package):
    package.scored_profiles = []
    (package.dir / "profiles/rows_baseline.bsl").unlink()
    assert not validate_platform_package(package)


@pytest.mark.parametrize("name", ["canonical.bsl", "alternative.bsl", "profiles/main_baseline.bsl"])
def test_unrelated_function_is_not_a_valid_anchor(package, name):
    (package.dir / name).write_text("Функция Другая() Экспорт\nКонецФункции")
    assert name in " ".join(validate_platform_package(package))


def test_metadata_and_document(package):
    package.expected_objects.append("Документ.НетДокумента")
    assert "НетДокумента" in " ".join(validate_platform_package(package))
    package.expected_objects.pop()
    package.candidate_object_document = "НетДокумента"
    assert "candidate_object_document" in " ".join(validate_platform_package(package))


@pytest.mark.parametrize("issue", ["object", "column", "ref", "type", "duplicate"])
def test_broken_fixtures(package, issue):
    path = package.dir / "fixtures.yaml"
    data = yaml.safe_load(path.read_text())
    goods = data["catalogs"]["Номенклатура"]
    if issue == "object":
        data["catalogs"]["Ошибка"] = []
    elif issue == "column":
        goods[0]["Ошибка"] = 1
    elif issue == "duplicate":
        goods[1]["ref"] = goods[0]["ref"]
    else:
        value = "Ошибка" if issue == "ref" else data["catalogs"]["Поставщики"][0]["ref"]
        data["info_records"]["Штрихкоды"][0]["Номенклатура"] = value
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False))
    errors = " ".join(validate_platform_package(package))
    assert "fixtures.yaml" in errors
    assert {"ref": "ссылка", "type": "ссылка", "duplicate": "повторный"}.get(
        issue, "Ошибка"
    ) in errors


def test_standard_fields_and_duplicate_yaml(package):
    path = package.dir / "fixtures.yaml"
    data = yaml.safe_load(path.read_text())
    data["catalogs"]["Номенклатура"][0]["Код"] = "001"
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False))
    assert not validate_platform_package(package)
    path.write_text("catalogs: {}\ncatalogs: {}\n")
    assert "Повтор ключа" in " ".join(validate_platform_package(package))


def test_performance_growth_and_sizes(package):
    package.perf.grow = {"catalog": {"name": "Несуществующий"}}
    assert "profiles/main.yaml: grow" in " ".join(validate_platform_package(package))
    package.perf.sizes = [1, 2]
    assert "sizes" in " ".join(validate_platform_package(package))


def test_no_execution_on_package_failure(package, monkeypatch):
    (package.dir / "canonical.bsl").unlink()
    monkeypatch.setattr(check, "load_tasks", lambda **kw: [package])
    monkeypatch.setattr(check, "_check_canonicals", lambda *a: pytest.fail("Запуск эталонов"))
    sections, ok = check.run_checks(release=RELEASE)
    assert not ok
    assert any(package.id in msg and "canonical.bsl" in msg for st, msg in sections[-1]["items"])


def test_cli_static_selection(monkeypatch, capsys):
    monkeypatch.setattr(check, "_check_canonicals", lambda *a: pytest.fail("Запуск эталонов"))
    monkeypatch.setattr(check, "_check_instruments", lambda: pytest.fail("Запуск инструментов"))
    args = ["check", "--static", "--release", RELEASE, "--task"]
    assert cli.main([*args, "P1-1-001"]) == 0
    text = capsys.readouterr().out
    assert "P1-1-001" in text and "P1-1-002" not in text
    assert cli.main([*args, "unknown"]) == 1


def test_account_must_belong_to_register_chart(bank, tmp_path):
    task = bank["P1-1-022"].model_copy(deep=True)
    task.dir = copytree(task.dir, tmp_path / task.dir.name)
    path = task.dir / "fixtures.yaml"
    data = yaml.safe_load(path.read_text())
    block = data["accounting_records"]["Хозрасчетный"]
    block["records"][0]["СчетДт"] = data["accounts"]["Управленческий"][0]["ref"]
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    assert "СчетДт" in " ".join(validate_platform_package(task))


def test_tests_must_preserve_platform_diagnostics(package):
    (package.dir / "tests.bsl").write_text("{{ENTRY}}(); Лев(ОписаниеОшибки(),100)")
    assert "обрезает" in " ".join(validate_platform_package(package))


def test_schema_error_stops_before_execution(monkeypatch):
    def invalid(**kwargs):
        raise ValueError("profiles/rows.yaml")

    monkeypatch.setattr(check, "load_tasks", invalid)
    monkeypatch.setattr(check, "_check_canonicals", lambda *a: pytest.fail("Запуск эталонов"))
    sections, ok = check.run_checks(release=RELEASE)
    assert not ok and "profiles/rows.yaml" in sections[-1]["items"][0][1]


def test_mixed_main_layout(package):
    (package.dir / "perf.yaml").touch()
    assert "конфликт" in " ".join(validate_platform_package(package))


@pytest.mark.parametrize("change", ["unknown", "negative", "overflow", "extra", "type", "empty"])
def test_invalid_controls(package, change):
    path = package.dir / "controls/manifest.yaml"
    data = yaml.safe_load(path.read_text())
    if change == "unknown":
        data["passed"]["../outside.bsl"] = 1
    elif change == "extra":
        (path.parent / "other.bsl").touch()
    elif change == "empty":
        data["passed"] = {}
    else:
        data["passed"]["wrong_price.bsl"] = {"negative": -1, "overflow": 13, "type": True}[change]
    path.write_text(yaml.safe_dump(data))
    assert "controls/manifest.yaml" in " ".join(validate_platform_package(package))


@pytest.mark.parametrize("problem", [None, "count", "infra", "platform", "total"])
def test_control_cli(package, monkeypatch, problem):
    from harness.execute.onec.runner import OneCRunResult

    monkeypatch.setattr(check, "load_tasks", lambda **kw: [package])
    monkeypatch.setattr(check.onec, "available", lambda: True)
    monkeypatch.setattr(
        check.onec,
        "verify_platform",
        lambda profile: {"build": profile.platform.build, "image_id": "test"},
    )
    monkeypatch.setattr(check, "_check_canonicals", lambda *a: pytest.fail("Запуск эталонов"))
    calls = []

    def run(code, folder, work, patterns):
        calls.append(work.name)
        passed = {"wrong_ambiguity": 10, "wrong_fallback": 11, "wrong_price": 2}[work.name]
        return OneCRunResult(
            status="infra_error" if problem == "infra" else "ok",
            passed=passed + int(problem == "count"),
            total=11 if problem == "total" else 12,
            platform_errors=["Ошибка"] if problem == "platform" else [],
        )

    monkeypatch.setattr(check.onec, "run_candidate", run)
    assert cli.main(["check", "--release", RELEASE, "--task", package.id, "--controls"]) == int(
        problem is not None
    )
    assert len(calls) == 3


def test_controls_absent(package, monkeypatch):
    (package.dir / "controls/manifest.yaml").unlink()
    monkeypatch.setattr(check, "load_tasks", lambda **kw: [package])
    assert not check.run_checks(release=RELEASE, controls=True)[1]


def test_fingerprint_includes_scored_profiles(package, monkeypatch):
    from harness.report import submit

    monkeypatch.setattr(submit, "load_tasks", lambda **kw: [package])
    before = submit.benchmark_fingerprint(RELEASE)
    for name in ("main", "rows"):
        path = package.dir / "profiles" / f"{name}.yaml"
        path.write_text(path.read_text() + "\n# edit\n")
        after = submit.benchmark_fingerprint(RELEASE)
        assert before != after
        before = after
