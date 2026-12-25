"""Тесты генератора фикстур (harness/execute/onec/fixtures_gen.py).

Фикстуры — это УСЛОВИЕ задачи, записанное в базу. Ошибка здесь не видна ни в одном балле:
она выглядит как провал модели. Поэтому обязательность даты движения закреплена тестом.
"""

from __future__ import annotations

import glob

import pytest
import yaml

from harness.execute.onec.fixtures_gen import generate_fixtures_module


def _fixtures(period: str | None) -> dict:
    rec = {"Склад": "Основной", "Номенклатура": "Товар1", "ВНаличии": 100}
    if period:
        rec = {"Период": period, **rec}
    return {
        "catalogs": {"Склады": [{"ref": "Основной", "Наименование": "Осн"}]},
        "register_records": {"ТоварыНаСкладах": {"registrar": "ВводОстатков", "records": [rec]}},
    }


def test_movement_without_a_date_is_rejected():
    """Без явной даты движение попадало на момент прогона — и срез остатков его не видел.

    Виртуальная таблица остатков границу НЕ включает. Решение, честно передавшее текущую
    дату параметром момента, получало ПУСТОЙ регистр и теряло все тесты: падал стенд, а не
    код (поймано на B14, латентно жило в B1). Исход вдобавок зависел от того, разошлись ли
    запись фикстуры и запрос кандидата на секунду. Молчаливый дефолт недопустим.
    """
    with pytest.raises(ValueError, match="не задан Период"):
        generate_fixtures_module(_fixtures(None))


def test_movement_with_an_explicit_date_is_generated():
    code = generate_fixtures_module(_fixtures("2026-01-15"))
    assert "ТекущаяДата()" not in code  # дата берётся из фикстуры, а не из часов машины
    assert "2026" in code


@pytest.mark.parametrize("path", sorted(glob.glob("tasks/prism-1/1.0/category_b/*/fixtures.yaml")))
def test_every_task_fixture_builds(path):
    """Гейт на банк: ни одна задача не должна полагаться на молчаливую дату."""
    generate_fixtures_module(yaml.safe_load(open(path, encoding="utf-8")))


def test_document_with_tabular_section_and_datetime_is_generated():
    fixtures = yaml.safe_load("""
catalogs:
  Склады: [{ref: С1, Наименование: Основной}]
documents:
  Инвентаризация:
    - ref: ИНВ1
      Дата: 2026-03-10T12:30:45
      Склад: С1
      Товары: [{Номенклатура: С1, Количество: 2}]
register_records:
  ТоварыНаСкладах:
    registrar: ВводОстатков
    records: [{Период: 2026-03-10T18:00:00, Склад: С1, Количество: 1}]
""")
    code = generate_fixtures_module(fixtures)
    assert 'Об.Номер = "ИНВ1"' in code
    assert "Дата(2026, 3, 10, 12, 30, 45)" in code
    assert "Дата(2026, 3, 10, 18, 0, 0)" in code
    assert ".Товары.Добавить()" in code
    assert "Стр.Количество = 2;" in code


def test_document_without_date_is_rejected():
    with pytest.raises(ValueError, match="не задана Дата"):
        generate_fixtures_module({"documents": {"Инвентаризация": [{"ref": "И1"}]}})


def test_multiple_movements_share_declared_registrar_without_replacement():
    fixtures = yaml.safe_load("""
documents:
  ВводОстатков: [{ref: ВО1, Дата: 2026-03-10T18:00:00}]
register_records:
  ТоварыНаСкладах:
    registrar: ВводОстатков
    records:
      - {registrar_ref: ВО1, Период: 2026-03-10T18:00:00, Количество: 1}
      - {registrar_ref: ВО1, Период: 2026-03-10T18:00:00, Количество: 2}
""")
    code = generate_fixtures_module(fixtures)
    assert code.count("Набор.Добавить()") == 2
    assert code.count("Набор.Записать()") == 1
    assert code.count("Документы.ВводОстатков.СоздатьДокумент()") == 1


def test_unknown_document_registrar_is_rejected():
    with pytest.raises(ValueError, match="неизвестный registrar_ref"):
        generate_fixtures_module(
            {
                "register_records": {
                    "Р": {
                        "registrar": "Док",
                        "records": [{"registrar_ref": "Нет", "Период": "2026-01-01"}],
                    }
                }
            }
        )


def test_posting_flag_and_document_number_validation():
    code = generate_fixtures_module(
        yaml.safe_load("""
documents:
  Док: [{ref: И1, Дата: 2026-01-01, posted: true}]
""")
    )
    assert "Записать(РежимЗаписиДокумента.Проведение)" in code
    with pytest.raises(ValueError, match="длиннее 11"):
        generate_fixtures_module(
            {"documents": {"Док": [{"ref": "123456789012", "Дата": "2026-01-01"}]}}
        )
