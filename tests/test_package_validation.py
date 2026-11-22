"""Проверка пакетов до запуска 1С. Изменяем только временные копии."""

from shutil import copytree

import pytest
import yaml

from harness.bank.tasks import load_tasks
from harness.bank.validation import validate_platform_package

RELEASE = "prism-1.1-1226"


@pytest.fixture(scope="module")
def bank():
    return {t.id: t for t in load_tasks(release=RELEASE)}


@pytest.fixture
def package(bank, tmp_path):
    task = bank["P1-1-001"].model_copy(deep=True)
    task.dir = copytree(task.dir, tmp_path / task.dir.name)
    return task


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
