"""Сверка инструментов агента с XML, который получает 1С. Без сети и запуска платформы."""

from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
import yaml

from harness.generate.context import SpecMetadataProvider
from harness.synthconfig import build

BANK = Path(__file__).resolve().parents[1] / "tasks/prism-1/1.1"
KINDS = {
    "Catalog": "Справочник",
    "Document": "Документ",
    "InformationRegister": "РегистрСведений",
    "AccumulationRegister": "РегистрНакопления",
    "AccountingRegister": "РегистрБухгалтерии",
    "ChartOfAccounts": "ПланСчетов",
    "ChartOfCharacteristicTypes": "ПланВидовХарактеристик",
    "Constant": "Константа",
    "Enum": "Перечисление",
}


def xml_type(node):
    members = []
    for value in node.findall("Type"):
        t = value.text
        if t == "xs:decimal":
            t = f"Число {node.findtext('.//Digits')}.{node.findtext('.//FractionDigits')}"
        elif t == "xs:string":
            t = f"Строка {node.findtext('.//Length')}"
        elif t.startswith("cfg:"):
            kind, name = t[4:].split(".")
            t = f"{KINDS[kind.removesuffix('Ref')]}Ссылка.{name}"
        else:
            t = {"xs:dateTime": "Дата", "xs:boolean": "Булево"}[t]
        members.append(t)
    return members


def check_fields(obj, text):
    if obj.tag == "Enum":
        expected = [v.findtext("Properties/Name") for v in obj.findall("ChildObjects/EnumValue")]
        assert expected
        line = next(s.strip() for s in text.splitlines() if s.strip().startswith("значения:"))
        assert line.removeprefix("значения:").strip().split(", ") == expected
        return
    for field in obj.findall("ChildObjects/*"):
        name = field.findtext("Properties/Name")
        if field.tag == "TabularSection":
            line = next(
                s for s in text.splitlines() if s.strip().startswith(f"табличная часть {name}:")
            )
            check_fields(field, line)
        else:
            types = xml_type(field.find("Properties/Type"))
            description = types[0] if len(types) == 1 else "составной: " + ", ".join(types)
            assert f"{name} ({description})" in text


@pytest.mark.parametrize("task", sorted(BANK.glob("*/task.yaml")), ids=lambda p: p.parent.name)
def test_discovery_matches_config_xml(task, tmp_path):
    spec = yaml.safe_load(task.with_name("config_spec.yaml").read_text(encoding="utf-8"))
    provider = SpecMetadataProvider(spec)
    empty = tmp_path / "empty"
    empty.mkdir()
    (empty / "Configuration.xml").write_text("<Configuration/>", encoding="utf-8")
    out = tmp_path / "config"
    build(spec, empty, out)
    objects = set()
    for path in out.glob("*/*.xml"):
        root = ET.parse(path).getroot()
        for element in root.iter():
            element.tag = element.tag.split("}")[-1]
        obj = root[0]
        props = obj.find("Properties")
        name = props.findtext("Name")
        kind = KINDS[obj.tag]
        full = f"{kind}.{name}"
        objects.add(full)
        assert full in provider.call("search_objects", {"query": name}).splitlines()
        assert full in provider.call("list_objects", {"kind": kind}).splitlines()
        text = provider.call("get_object_structure", {"name": full})
        assert text.splitlines()[0] == full
        check_fields(obj, text)
        for link in props.findall("RegisterRecords/Item") + props.findall("Owners/Item"):
            assert link.text.split(".")[1] in text
        for link in ("ChartOfAccounts", "ExtDimensionTypes"):
            if props.find(link) is not None:
                assert props.findtext(link).split(".")[1] in text
        if props.find("Type") is not None:
            for t in xml_type(props.find("Type")):
                assert t in text
        if obj.tag == "InformationRegister":
            period = props.findtext("InformationRegisterPeriodicity")
            assert ("непериодический" if period == "Nonperiodical" else period) in text
            assert (
                "независимый"
                if props.findtext("WriteMode") == "Independent"
                else "подчинён регистратору"
            ) in text
        if obj.tag == "AccumulationRegister":
            assert ("остатки" if props.findtext("RegisterType") == "Balance" else "обороты") in text
    assert objects == set(provider.call("list_objects", {}).splitlines())
    spec = yaml.safe_load(task.read_text(encoding="utf-8"))
    assert set(spec["metadata"]["expected_objects"]) <= objects


def test_same_name_in_two_kinds():
    provider = SpecMetadataProvider({"catalogs": {"Коды": {}}, "documents": {"Коды": {}}})
    names = {"Справочник.Коды", "Документ.Коды"}
    assert set(provider.call("search_objects", {"query": "код"}).splitlines()) == names
    for name in names:
        assert provider.call("get_object_structure", {"name": name}).splitlines()[0] == name
    for name in ("Коды", "РегистрСведений.Коды"):
        assert "не найден" in provider.call("get_object_structure", {"name": name})


def test_recorder_and_predefined_metadata():
    provider = SpecMetadataProvider(
        {
            "catalogs": {"Валюты": {"predefined": ["Рубль", {"name": "Евро"}]}},
            "documents": {"УстановкаЦен": {"info_registers": ["Цены"]}},
            "information_registers": {"Цены": {"write_mode": "RecorderSubordinate"}},
        }
    )

    def describe(name):
        return provider.call("get_object_structure", {"name": name})

    assert "Рубль, Евро" in describe("Валюты")
    assert "Цены" in describe("УстановкаЦен")
    assert "подчинён регистратору" in describe("Цены")


def test_enum_values_visible_to_model(tmp_path):
    task_dir = tmp_path / "example"
    task_dir.mkdir()
    task = task_dir / "task.yaml"
    task.write_text("metadata:\n  expected_objects: [Перечисление.Приоритеты]\n", encoding="utf-8")
    (task_dir / "config_spec.yaml").write_text(
        "enums:\n  Приоритеты: [Обычный, Срочный, Особый]\n", encoding="utf-8"
    )
    test_discovery_matches_config_xml(task, tmp_path)
