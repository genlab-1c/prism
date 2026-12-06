"""Проверка сборки модулей без Docker и без пакетов нового выпуска."""

import pytest
import yaml

from harness.execute.onec import assemble, perf_run, runner


def package(root, document="Заказ", *, number=1):
    interface = {"entry_point_patterns": ["ОбработкаПроведения"]}
    if document:
        interface["candidate_object_document"] = document
    meta = {
        "id": f"P1-9-{number:03d}",
        "name": "Проверка",
        "authors": [{"name": "Автор"}],
        "difficulty": "medium",
        "tags": {"type": ["document"]},
        "prompt": "Пример",
        "interface": interface,
        "metadata": {"expected_objects": ["Документ.Заказ"]},
        "evaluation": {"optimization_applicable": False},
    }
    (root / "task.yaml").write_text(yaml.safe_dump(meta), encoding="utf-8")
    (root / "config_spec.yaml").write_text("documents: {Заказ: {}}", encoding="utf-8")
    (root / "fixtures.yaml").write_text("{}", encoding="utf-8")
    (root / "tests.bsl").write_text("// {{ENTRY}}", encoding="utf-8")
    return root


def build(task, root, entry):
    empty = root / "empty"
    empty.mkdir()
    (empty / "Configuration.xml").write_text(
        "\t\t\t<Language>Русский</Language>\n", encoding="utf-8"
    )
    out = root / "cfg"
    code = f"&НаСервере\nПроцедура {entry}(Отказ)\nКонецПроцедуры"
    assemble.assemble_run_config(task, code, entry, empty, out)
    assert f"// {entry}" in (out / "CommonModules/Тесты/Ext/Module.bsl").read_text(
        encoding="utf-8-sig"
    )
    return out


def test_common_module_exports_entry(tmp_path):
    out = build(package(tmp_path, None), tmp_path, "Выполнить")
    code = (out / "CommonModules/КодКандидата/Ext/Module.bsl").read_text(encoding="utf-8-sig")
    assert code.startswith("Процедура Выполнить(Отказ) Экспорт")
    assert "<CommonModule>КодКандидата</CommonModule>" in (out / "Configuration.xml").read_text()


@pytest.mark.parametrize("load", [False, True])
def test_document_module(tmp_path, load):
    task = package(tmp_path)
    if load:
        task = perf_run._synth_perf_task(
            task, {"grow": {}, "call": "// {{ENTRY}}"}, 2, tmp_path / "load"
        )
    out = build(task, tmp_path, "ОбработкаПроведения")
    code = (out / "Documents/Заказ/Ext/ObjectModule.bsl").read_text(encoding="utf-8-sig")
    assert code == "Процедура ОбработкаПроведения(Отказ)\nКонецПроцедуры"
    assert not (out / "CommonModules/КодКандидата.xml").exists()
    assert "КодКандидата" not in (out / "Configuration.xml").read_text()


def test_before_write_guard_only_for_fixture_records(tmp_path):
    out = build(package(tmp_path), tmp_path, "ПередЗаписью")
    code = (out / "Documents/Заказ/Ext/ObjectModule.bsl").read_text(encoding="utf-8-sig")
    assert code.count('ДополнительныеСвойства.Свойство("PRISMФикстура")') == 1


@pytest.mark.parametrize("document", ["НетДокумента", "../Заказ"])
def test_invalid_document_fails_before_build(tmp_path, document):
    with pytest.raises(ValueError, match="candidate_object_document"):
        build(package(tmp_path, document), tmp_path, "ОбработкаПроведения")
    assert not (tmp_path / "cfg").exists()


def test_document_requires_matching_handler():
    helper = "Function Helper()\nEndFunction"
    patterns = ["ОбработкаПроведения"]
    assert runner.detect_entry_point(helper, patterns) == "Helper"
    assert runner.detect_entry_point(helper, patterns, document=True) is None
    code = helper + "\nПроцедура ОбработкаПроведения(Отказ)\nКонецПроцедуры"
    assert runner.detect_entry_point(code, patterns, document=True) == "ОбработкаПроведения"


def test_document_compile_errors_are_scoped_to_its_module(tmp_path):
    marker = assemble.module_marker("Заказ")
    text = (
        "{ОбщийМодуль.Тесты.Модуль(2)}: Заказ\n"
        "{Документ.ЗаказКлиента.МодульОбъекта(4,2)}: Другая ошибка\n"
        "{Документ.Заказ.МодульОбъекта(7,3)}: Ожидается выражение"
    )
    assert runner._parse_compile_log(text, marker) == ([7], ["Ожидается выражение"])
    assert runner._parse_compile_log(text) == ([], [])
    (tmp_path / "check.log").write_text(text, encoding="utf-8")
    result = runner._verdict(tmp_path, "ОбработкаПроведения", False, candidate_marker=marker)
    assert result.status == "candidate_error"
    assert result.compile_error_lines == [7]


def test_module_changes_both_cache_keys(tmp_path):
    def keys(document):
        task = package(tmp_path, document)
        return (
            runner._run_key("код", task, "Ф"),
            perf_run._perf_key("код", task, {"grow": {}}, 2, "Ф"),
        )

    common, obj = keys(None), keys("Заказ")
    assert all(common) and all(obj)
    assert common[0] != obj[0] and common[1] != obj[1]


def test_load_size_is_rendered_before_entry_and_cache_lookup(tmp_path):
    task = package(tmp_path, None)
    template = "КодКандидата.{{ENTRY}}({{N}}, {{N}})"
    profile = {"grow": {}, "call": template}
    for size in (2, 17):
        load = perf_run._synth_perf_task(task, profile, size, tmp_path / "load")
        expected = "КодКандидата.{{ENTRY}}(" + f"{size}, {size})"
        assert expected in (load / "tests.bsl").read_text(encoding="utf-8")
        literal = dict(profile, call=expected)
        assert perf_run._perf_key("код", task, profile, size, "Ф") == perf_run._perf_key(
            "код", task, literal, size, "Ф"
        )
    assert profile["call"] == template
