"""Сборка прогонной конфигурации B-задачи: база из описания + добавление модулей прогона.

Выход — дерево /LoadConfigFromFiles:
  объекты задачи (config_spec.yaml → synthconfig)
  + код кандидата в общем модуле «КодКандидата» или в модуле объекта документа
  + общий модуль «Тесты»         (фикстуры из fixtures.yaml + проверки tests.bsl; ServerCall=true)
  + Ext/ManagedApplicationModule.bsl — триггер прогона (проверен исполнением):
      ПараметрЗапуска содержит «ПрогонТеста» → через ОбработчикОжидания выполнить
      Тесты.ПрогнатьТест(), записать результат в файл, завершить работу.

Грабли платформы (зафиксированы прогоном): модуль с ServerCall нельзя звать с сервера —
поэтому кандидат ServerCall=false, раннер-модуль ServerCall=true; после загрузки конфы
обязателен /UpdateDBCfg.
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path

from harness.bank.task_yaml import read_task_yaml
from harness.synthconfig import build as build_base_config
from harness.utils.yaml import read_yaml

from .fixtures_gen import generate_fixtures_module

BOM = "﻿"

CAND_CONTEXT = "КодКандидата.Модуль"


def module_marker(document: str | None) -> str:
    """Имя модуля для журнала компиляции и замеров обоих видов."""
    return f"Документ.{document}.МодульОбъекта" if document else CAND_CONTEXT


_CM_XML = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<MetaDataObject xmlns="http://v8.1c.ru/8.3/MDClasses" xmlns:v8="http://v8.1c.ru/8.1/data/core" '
    'xmlns:xr="http://v8.1c.ru/8.3/xcf/readable" xmlns:xs="http://www.w3.org/2001/XMLSchema" '
    'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" version="2.20">\n'
    '\t<CommonModule uuid="{uid}">\n\t\t<Properties>\n\t\t\t<Name>{name}</Name>\n'
    "\t\t\t<Synonym><v8:item><v8:lang>ru</v8:lang><v8:content>{name}</v8:content></v8:item></Synonym>\n"
    "\t\t\t<Global>false</Global>\n\t\t\t<ClientManagedApplication>false</ClientManagedApplication>\n"
    "\t\t\t<Server>true</Server>\n\t\t\t<ExternalConnection>false</ExternalConnection>\n"
    "\t\t\t<ClientOrdinaryApplication>false</ClientOrdinaryApplication>\n"
    "\t\t\t<ServerCall>{servercall}</ServerCall>\n\t\t\t<Privileged>true</Privileged>\n"
    "\t\t\t<ReturnValuesReuse>DontUse</ReturnValuesReuse>\n\t\t</Properties>\n\t</CommonModule>\n"
    "</MetaDataObject>\n"
)

_HANDLER = """Процедура ПриНачалеРаботыСистемы()
\tЕсли СтрНайти(ПараметрЗапуска, "ПрогонТеста") > 0 Тогда
\t\tПодключитьОбработчикОжидания("ПрогонТестаОбработчик", 1, Истина);
\tКонецЕсли;
КонецПроцедуры

Процедура ПрогонТестаОбработчик() Экспорт
\tПопытка
\t\tРезультат = Тесты.ПрогнатьТест();
\tИсключение
\t\tРезультат = "КЛИЕНТ_ИСКЛЮЧЕНИЕ: " + ОписаниеОшибки();
\tКонецПопытки;
\tТекст = Новый ТекстовыйДокумент;
\tТекст.УстановитьТекст(Результат);
\tТекст.Записать("{result_path}");
\tЗавершитьРаботуСистемы(Ложь);
КонецПроцедуры
"""


def _add_common_module(out_cfg: Path, name: str, body: str, servercall: bool) -> None:
    (out_cfg / "CommonModules").mkdir(exist_ok=True)
    (out_cfg / "CommonModules" / f"{name}.xml").write_text(
        _CM_XML.format(uid=uuid.uuid4(), name=name, servercall=str(servercall).lower()),
        encoding="utf-8",
    )
    ext = out_cfg / "CommonModules" / name / "Ext"
    ext.mkdir(parents=True, exist_ok=True)
    (ext / "Module.bsl").write_text(BOM + body, encoding="utf-8")


# Директивы компиляции модуля ФОРМЫ (&НаКлиенте/&НаСервере/…БезКонтекста). Порядок альтернатив —
# от длинной к короткой, иначе «&НаКлиентеНаСервере» частично съест «&НаКлиенте».
_FORM_DIRECTIVE_RE = re.compile(
    r"(?im)^[ \t]*&(?:"
    r"НаКлиентеНаСервереБезКонтекста|НаКлиентеНаСервере|"
    r"НаСервереБезКонтекста|НаСервере|НаКлиенте"
    r")[ \t]*(?:\r?\n|$)"
)


def strip_form_directives(code: str) -> str:
    """Убрать директивы компиляции модуля формы (&НаСервере… / &НаКлиенте…).

    Кандидат собирается ОБЩИМ модулем, а эти директивы валидны только в модуле формы: в общем
    модуле помеченный ими метод компилируется, но не виден снаружи → тесты падают на «Метод
    объекта не обнаружен», хотя логика цела. Промпт не говорит, что код идёт «библиотекой» под
    тесты, — модель угадывает, будто пишет серверный обработчик формы. Та же угаданная конвенция
    окружения, что и с «Экспорт» (см. ensure_exported): снимаем директивы, чтобы M мерил ЛОГИКУ.
    """
    return _FORM_DIRECTIVE_RE.sub("", code)


def ensure_exported(code: str, entry: str) -> str:
    """Дописать «Экспорт» точке входа, если его нет.

    Точку входа тесты зовут из ДРУГОГО модуля (Тесты → КодКандидата.<entry>), а в 1С метод
    общего модуля виден снаружи только с «Экспорт». Промпт про это не говорит — модель не знает,
    что её код идёт «библиотекой» под тесты. Поэтому меряем ЛОГИКУ, а не угаданную конвенцию вызова:
    рабочая функция без «Экспорт» больше не проваливается на «Метод объекта не обнаружен».
    """
    pat = re.compile(
        r"(?im)^([ \t]*(?:Функция|Процедура|Function|Procedure)[ \t]+"
        + re.escape(entry)
        + r"[ \t]*\([^)]*\))([ \t]*)(Экспорт\b|Export\b)?"
    )

    def repl(m: re.Match) -> str:
        return m.group(0) if m.group(3) else m.group(1) + " Экспорт"

    new, n = pat.subn(repl, code, count=1)
    return new if n else code


def assemble_run_config(
    task_dir: Path,
    candidate_code: str,
    entry: str,
    empty_cfg: Path,
    out_cfg: Path,
    result_path: str = "/work/result.txt",
) -> None:
    """Собрать готовую к загрузке конфигурацию прогона одного кандидата."""
    spec = read_yaml(task_dir / "config_spec.yaml")
    object_document = read_task_yaml(task_dir / "task.yaml").get("candidate_object_document")
    if object_document and object_document not in (spec.get("documents") or {}):
        raise ValueError(f"candidate_object_document: неизвестный документ {object_document}")
    build_base_config(spec, empty_cfg, out_cfg)

    prepared = strip_form_directives(candidate_code)
    if object_document:
        target = out_cfg / "Documents" / object_document / "Ext" / "ObjectModule.bsl"
        target.parent.mkdir(parents=True, exist_ok=True)
        # Только служебные записи тестов. У свежего объекта, прочитанного из ИБ,
        # ДополнительныеСвойства пусты, включая сценарии перепроведения.
        if (entry or "").casefold() in {"передзаписью", "beforewrite"}:
            prepared = re.sub(
                r"(?im)^([ \t]*(?:Процедура|Procedure)\s+(?:ПередЗаписью|BeforeWrite)\s*\([^)]*\)(?:[ \t]+(?:Экспорт|Export))?)",
                r'\1\n    Если ДополнительныеСвойства.Свойство("PRISMФикстура") Тогда Возврат; КонецЕсли;\n',
                prepared,
                count=1,
            )
        target.write_text(BOM + prepared, encoding="utf-8")
    else:
        prepared = ensure_exported(prepared, entry)
        _add_common_module(out_cfg, "КодКандидата", prepared, servercall=False)

    # тесты: сгенерённые фикстуры + проверки задачи с подставленным именем функции
    fixtures = read_yaml(task_dir / "fixtures.yaml")
    checks = (task_dir / "tests.bsl").read_text(encoding="utf-8-sig").replace("{{ENTRY}}", entry)
    _add_common_module(
        out_cfg, "Тесты", generate_fixtures_module(fixtures) + "\n" + checks, servercall=True
    )

    # триггер прогона
    ext = out_cfg / "Ext"
    ext.mkdir(exist_ok=True)
    (ext / "ManagedApplicationModule.bsl").write_text(
        BOM + _HANDLER.format(result_path=result_path), encoding="utf-8"
    )

    # объявить общие модули в Configuration.xml
    conf = out_cfg / "Configuration.xml"
    s = conf.read_text(encoding="utf-8-sig")
    anchor = "\t\t\t<Language>Русский</Language>\n"
    decl = (
        anchor
        + ("" if object_document else "\t\t\t<CommonModule>КодКандидата</CommonModule>\n")
        + "\t\t\t<CommonModule>Тесты</CommonModule>\n"
    )
    if anchor not in s:
        raise RuntimeError("Configuration.xml: не найден якорь <Language>Русский</Language>")
    conf.write_text(BOM + s.replace(anchor, decl, 1), encoding="utf-8")
