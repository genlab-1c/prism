"""Генерация BSL-фикстур из fixtures.yaml задачи категории B.

fixtures.yaml (декларативно) → текст BSL-процедур для модуля «Тесты»:

    СоздатьФикстуры()  — создаёт элементы/группы справочников, движения регистров
                         накопления и записи регистров сведений
    Спр(Справочник, Наименование) — поиск ссылки (используется и проверками задачи)

Приёмы — проверенные прогоном:
 - документ: блок documents[Имя] со служебными ref/Дата/posted; остальные
   ключи → реквизиты или списки строк табличных частей. ref записывается в Номер;
 - элемент справочника: служебные ключи ref/Наименование/isFolder/parent, остальные
   ключи → РЕКВИЗИТЫ справочника (config_spec.catalogs.<имя>.attributes), напр. ИНН,
   Коэффициент; ключ со значением-СПИСКОМ → строки табличной части справочника
   (config_spec.catalogs.<имя>.tabular_sections), напр. ТЧ Материалы спецификации;
 - булево: true/false в YAML → Истина/Ложь; перечисление: строка вида
   "Перечисления.<Имя>.<Значение>" пробрасывается как ссылка перечисления;
 - константы: блок constants (имя → значение) → Константы.<Имя>.Установить(...);
 - подчинённый справочник: ключ owner у элемента (ref владельца, объявлен раньше) →
   Об.Владелец = ...; виды субконто (элементы ПВХ): блок characteristics (ref/
   Наименование/ТипЗначения) → СоздатьЭлемент с ОписаниеТипов;
 - счета: блок accounts[ПланСчетов] (ref/Код/Наименование/Вид/subconto[]) →
   ПланыСчетов.X.СоздатьСчет, Вид=ВидСчета.<...>, subconto → ТЧ ВидыСубконто;
 - проводки: блок accounting_records[Регистр] (registrar + records со СчетДт/СчетКт/
   Сумма; СубконтоДт/СубконтоКт = {видСубконто_ref: значение_ref} → запись по индексу);
 - движения регистра накопления: документ-регистратор + НаборЗаписей с
   Отбор.Регистратор (без регистратора стандартный регистр не записать);
 - ВидДвижения: Приход (по умолчанию) | Расход — поле «ВидДвижения» в записи РН
   → ВидДвиженияНакопления.<значение> (расходные движения для оборотов/контроля);
 - записи независимого регистра сведений: МенеджерЗаписи (регистратор не нужен);
 - дата и время в YAML (date/datetime) → Дата(ГГГГ,ММ,ДД[,ЧЧ,ММ,СС]);
 - registrar_ref в движении → ref уже созданного документа; записи с одним
   регистратором пишутся одним набором;
 - значение "$регистратор" в поле записи РН → ссылка на документ-регистратор
   этой записи (измерение «Партия» в FIFO-задачах).
"""

from __future__ import annotations

import datetime

# Метка «дата не важна» для синтетики нагрузочного замера (см. _period).
NOW_MARKER = "$now"


def _period(rec: dict, reg_name: str, var_names: dict[str, str]) -> str:
    """Дата движения — обязательна и явная.

    Раньше при отсутствии поля молча подставлялась ТекущаяДата(), то есть момент самого
    прогона. Виртуальные таблицы остатков границу НЕ включают, поэтому решение, честно
    передавшее текущую дату параметром момента, видело ПУСТОЙ регистр и теряло все тесты:
    падал стенд, а не код. Вдобавок исход зависел от того, разошлись ли запись фикстуры и
    запрос кандидата на секунду. Поймано на B14, латентно жило в B1; остальные 14 задач
    дату и так задавали. Молчаливый дефолт тут недопустим: дата движения — часть условия.
    """
    if rec.get("Период") == NOW_MARKER:
        # Единственное законное исключение — синтетические движения НАГРУЗОЧНОГО замера
        # (scale_fixtures). Там корректность не проверяется, считается число обращений к
        # СУБД, и дата движения на смысл замера не влияет. Метка явная, чтобы намерение
        # было видно в данных, а не пряталось в отсутствии поля.
        return "ТекущаяДата()"
    if "Период" not in rec:
        raise ValueError(
            f"fixtures: у движения регистра «{reg_name}» не задан Период. Дата обязана быть "
            f"явной и в ПРОШЛОМ: иначе движение попадает на момент прогона, а срез остатков "
            f"на ту же дату его не видит"
        )
    return _bsl_value(rec["Период"], var_names)


def _bsl_str(s: str) -> str:
    return '"' + str(s).replace('"', '""') + '"'


def _bsl_value(value, var_names: dict[str, str]) -> str:
    """Значение поля записи → выражение BSL (ссылка/перечисление/булево/число/дата/строка)."""
    if isinstance(value, str) and value in var_names:
        return var_names[value]
    if isinstance(value, str) and (
        value.startswith("Перечисления.") or value.startswith("Справочники.")
    ):
        return value  # готовое BSL: Перечисления.X.Y / Справочники.X.Предопределённый
    if isinstance(value, datetime.datetime):
        return (
            f"Дата({value.year}, {value.month}, {value.day}, "
            f"{value.hour}, {value.minute}, {value.second})"
        )
    if isinstance(value, datetime.date):
        return f"Дата({value.year}, {value.month}, {value.day})"
    if isinstance(value, bool):
        return "Истина" if value else "Ложь"
    if isinstance(value, (int, float)):
        return str(value)
    return _bsl_str(value)


def generate_fixtures_module(fixtures: dict) -> str:
    """fixtures.yaml (dict) → BSL: Спр() + СоздатьФикстуры()."""
    lines: list[str] = []

    # — универсальный поиск ссылки (нужен и проверкам задачи)
    lines += [
        "Функция Спр(ИмяСправочника, Наименование) Экспорт",
        "\tВозврат Справочники[ИмяСправочника].НайтиПоНаименованию(Наименование, Истина);",
        "КонецФункции",
        "",
    ]

    body: list[str] = []
    var_names: dict[str, str] = {}  # ref → имя переменной BSL
    doc_types: dict[str, str] = {}  # ref документа → имя типа для регистратора

    # — справочники: элементы и группы, иерархия по parent (порядок YAML = родители раньше).
    #   Служебные ключи — ниже в cat_reserved; прочие ключи трактуются как РЕКВИЗИТЫ
    #   справочника (config_spec.catalogs.<имя>.attributes) и присваиваются объекту.
    cat_reserved = {"ref", "Наименование", "isFolder", "parent", "owner"}
    for cat_name, items in (fixtures.get("catalogs") or {}).items():
        for item in items:
            ref = item["ref"]
            var = f"Ф_{ref}"
            var_names[ref] = var
            kind = "СоздатьГруппу" if item.get("isFolder") else "СоздатьЭлемент"
            body.append(f"\t{var}Об = Справочники.{cat_name}.{kind}();")
            body.append(f"\t{var}Об.Наименование = {_bsl_str(item['Наименование'])};")
            owner = item.get("owner")  # подчинённый справочник: владелец обязателен
            if owner:
                ovar = var_names.get(owner)
                if ovar is None:
                    raise ValueError(
                        f"fixtures: owner «{owner}» объявлен позже подчинённого «{ref}» — "
                        f"владельцы должны идти раньше в YAML"
                    )
                body.append(f"\t{var}Об.Владелец = {ovar};")
            parent = item.get("parent")
            if parent:
                pvar = var_names.get(parent)
                if pvar is None:
                    raise ValueError(
                        f"fixtures: parent «{parent}» объявлен позже ребёнка «{ref}» — "
                        f"родители должны идти раньше в YAML"
                    )
                body.append(f"\t{var}Об.Родитель = {pvar};")
            for field, value in item.items():
                if field in cat_reserved:
                    continue
                if isinstance(value, list):  # табличная часть справочника: строки-словари
                    for row in value:
                        body.append(f"\tСтр = {var}Об.{field}.Добавить();")
                        for col, cval in row.items():
                            body.append(f"\tСтр.{col} = {_bsl_value(cval, var_names)};")
                    continue
                body.append(f"\t{var}Об.{field} = {_bsl_value(value, var_names)};")
            body.append(f"\t{var}Об.Записать(); {var} = {var}Об.Ссылка;")
            body.append("")

    # — документы с реквизитами и табличными частями. ref — явный номер,
    #   по которому тесты могут получить ссылку через НайтиПоНомеру.
    for doc_name, docs in (fixtures.get("documents") or {}).items():
        for doc in docs:
            ref = doc.get("ref")
            if not isinstance(ref, str) or not ref:
                raise ValueError(f"fixtures: документ «{doc_name}» требует непустой ref-номер")
            if len(ref) > 11:
                raise ValueError(f"fixtures: номер документа «{ref}» длиннее 11 символов")
            if ref in var_names:
                raise ValueError(f"fixtures: повторный ref «{ref}»")
            if not isinstance(doc.get("posted", False), bool):
                raise ValueError(f"fixtures: posted у документа «{ref}» должен быть bool")
            if "Дата" not in doc:
                raise ValueError(f"fixtures: у документа «{doc_name}/{ref}» не задана Дата")
            var = f"Д_{len(var_names)}"
            body.append(f"\t{var}Об = Документы.{doc_name}.СоздатьДокумент();")
            body.append(f"\t{var}Об.Номер = {_bsl_str(ref)};")
            body.append(f"\t{var}Об.Дата = {_bsl_value(doc['Дата'], var_names)};")
            for field, value in doc.items():
                if field in {"ref", "Дата", "posted"}:
                    continue
                if isinstance(value, list):
                    for row in value:
                        if not isinstance(row, dict):
                            raise ValueError(
                                f"fixtures: строка {doc_name}/{ref}.{field} должна быть объектом"
                            )
                        body.append(f"\tСтр = {var}Об.{field}.Добавить();")
                        for col, cval in row.items():
                            body.append(f"\tСтр.{col} = {_bsl_value(cval, var_names)};")
                else:
                    body.append(f"\t{var}Об.{field} = {_bsl_value(value, var_names)};")
            if doc.get("posted"):
                body.append(f"\t{var}Об.Записать(РежимЗаписиДокумента.Проведение);")
            else:
                body.append(f"\t{var}Об.Записать();")
            var_names[ref] = f"{var}Об.Ссылка"
            doc_types[ref] = doc_name
            body.append("")

    # — виды характеристик/субконто (элементы ПВХ): создаются ДАННЫМИ. ТипЗначения —
    #   описание типа значения характеристики. Объявляются РАНЬШЕ счетов (счёт ссылается
    #   на вид субконто) и проводок.
    for pvc_name, kinds in (fixtures.get("characteristics") or {}).items():
        for kind in kinds:
            ref = kind["ref"]
            var = f"ВС_{ref}"
            var_names[ref] = var
            body.append(f"\t{var}Об = ПланыВидовХарактеристик.{pvc_name}.СоздатьЭлемент();")
            body.append(f"\t{var}Об.Наименование = {_bsl_str(kind['Наименование'])};")
            if kind.get("ТипЗначения"):
                body.append(
                    f"\t{var}Об.ТипЗначения = Новый ОписаниеТипов({_bsl_str(kind['ТипЗначения'])});"
                )
            body.append(f"\t{var}Об.Записать(); {var} = {var}Об.Ссылка;")
            body.append("")

    # — счета плана счетов: создаются ДАННЫМИ (не метаданными). Вид — системное
    #   перечисление ВидСчета (Активный/Пассивный/АктивноПассивный). Ключ subconto —
    #   список ref видов субконто (ТЧ ВидыСубконто счёта). Ключ parent — ref счёта-родителя
    #   (субсчёт; для запросов В ИЕРАРХИИ); родитель объявляется РАНЬШЕ субсчёта. Счета
    #   объявляются РАНЬШЕ проводок (проводки ссылаются на них по ref).
    for chart_name, accounts in (fixtures.get("accounts") or {}).items():
        for acc in accounts:
            ref = acc["ref"]
            var = f"Сч_{ref}"
            var_names[ref] = var
            body.append(f"\t{var}Об = ПланыСчетов.{chart_name}.СоздатьСчет();")
            body.append(f"\t{var}Об.Код = {_bsl_str(acc['Код'])};")
            body.append(
                f"\t{var}Об.Наименование = {_bsl_str(acc.get('Наименование', acc['Код']))};"
            )
            if acc.get("Вид"):
                body.append(f"\t{var}Об.Вид = ВидСчета.{acc['Вид']};")
            parent = acc.get("parent")  # субсчёт: родитель раньше в YAML
            if parent:
                pvar = var_names.get(parent)
                if pvar is None:
                    raise ValueError(
                        f"fixtures: parent-счёт «{parent}» объявлен позже субсчёта «{ref}» — "
                        f"родительские счета должны идти раньше в YAML"
                    )
                body.append(f"\t{var}Об.Родитель = {pvar};")
            for subref in acc.get("subconto", []):
                body.append(f"\t{var}Об.ВидыСубконто.Добавить().ВидСубконто = {var_names[subref]};")
            body.append(f"\t{var}Об.Записать(); {var} = {var}Об.Ссылка;")
            body.append("")

    # — движения регистров накопления: документ-регистратор + набор записей.
    #   Поле «Период» (date в YAML) задаёт и дату документа — порядок партий FIFO;
    #   «$регистратор» в значении поля → ссылка на документ этой записи.
    for reg_name, block in (fixtures.get("register_records") or {}).items():
        registrar = block.get("registrar")
        if not registrar:
            raise ValueError(
                f"fixtures: у регистра «{reg_name}» не задан registrar — "
                f"движения без документа-регистратора не записываются"
            )
        grouped: dict[str, list[dict]] = {}
        for idx, rec in enumerate(block.get("records", [])):
            ref = rec.get("registrar_ref")
            if ref:
                if ref not in doc_types:
                    raise ValueError(f"fixtures: неизвестный registrar_ref «{ref}»")
                if doc_types[ref] != registrar:
                    raise ValueError(
                        f"fixtures: registrar_ref «{ref}» имеет тип «{doc_types[ref]}», "
                        f"ожидался «{registrar}»"
                    )
                key = f"ref:{ref}"
            else:
                key = f"auto:{idx}"
            grouped.setdefault(key, []).append(rec)
        for key, records in grouped.items():
            if key.startswith("ref:"):
                registrar_expr = var_names[key[4:]]
            else:
                first_period = _period(records[0], reg_name, var_names)
                body.append(f"\tДок = Документы.{registrar}.СоздатьДокумент();")
                body.append(f"\tДок.Дата = {first_period}; Док.Записать();")
                registrar_expr = "Док.Ссылка"
            body.append(f"\tНабор = РегистрыНакопления.{reg_name}.СоздатьНаборЗаписей();")
            body.append(f"\tНабор.Отбор.Регистратор.Установить({registrar_expr});")
            for rec in records:
                period = _period(rec, reg_name, var_names)
                body.append(
                    f"\tЗ = Набор.Добавить(); З.Регистратор = {registrar_expr}; З.Период = {period};"
                )
                for field, value in rec.items():
                    if field in {"Период", "registrar_ref"}:
                        continue
                    if field == "ВидДвижения":
                        body.append(f"\tЗ.ВидДвижения = ВидДвиженияНакопления.{value};")
                    elif value == "$регистратор":
                        body.append(f"\tЗ.{field} = {registrar_expr};")
                    else:
                        body.append(f"\tЗ.{field} = {_bsl_value(value, var_names)};")
            body.append("\tНабор.Записать();")
            body.append("")

    # — записи независимого регистра сведений: МенеджерЗаписи (регистратор не нужен)
    for reg_name, records in (fixtures.get("info_records") or {}).items():
        for rec in records:
            body.append(f"\tМЗ = РегистрыСведений.{reg_name}.СоздатьМенеджерЗаписи();")
            for field, value in rec.items():
                body.append(f"\tМЗ.{field} = {_bsl_value(value, var_names)};")
            body.append("\tМЗ.Записать();")
            body.append("")

    # — записи ПОДЧИНЁННОГО регистра сведений (write_mode RecorderSubordinate): пишутся
    #   проведением документа → как у накопления, набор записей с Отбор.Регистратор,
    #   но без ВидДвижения. «Период» задаёт и дату документа-регистратора.
    for reg_name, block in (fixtures.get("info_register_records") or {}).items():
        registrar = block.get("registrar")
        if not registrar:
            raise ValueError(f"fixtures: у подчинённого РС «{reg_name}» не задан registrar")
        for rec in block.get("records", []):
            period = _period(rec, reg_name, var_names)
            body.append(f"\tДок = Документы.{registrar}.СоздатьДокумент();")
            body.append(f"\tДок.Дата = {period}; Док.Записать();")
            body.append(f"\tНабор = РегистрыСведений.{reg_name}.СоздатьНаборЗаписей();")
            body.append("\tНабор.Отбор.Регистратор.Установить(Док.Ссылка);")
            body.append(f"\tЗ = Набор.Добавить(); З.Регистратор = Док.Ссылка; З.Период = {period};")
            for field, value in rec.items():
                if field == "Период":
                    continue
                body.append(f"\tЗ.{field} = {_bsl_value(value, var_names)};")
            body.append("\tНабор.Записать();")
            body.append("")

    # — проводки регистра бухгалтерии: документ-регистратор + набор записей с
    #   корреспонденцией СчетДт/СчетКт и ресурсом Сумма (поля задаются прямо в записи).
    #   Счета — по ref (объявлены в accounts выше). Период задаёт и дату документа.
    for reg_name, block in (fixtures.get("accounting_records") or {}).items():
        registrar = block.get("registrar")
        if not registrar:
            raise ValueError(f"fixtures: у регистра бухгалтерии «{reg_name}» не задан registrar")
        for rec in block.get("records", []):
            period = _period(rec, reg_name, var_names)
            body.append(f"\tДок = Документы.{registrar}.СоздатьДокумент();")
            body.append(f"\tДок.Дата = {period}; Док.Записать();")
            body.append(f"\tНабор = РегистрыБухгалтерии.{reg_name}.СоздатьНаборЗаписей();")
            body.append("\tНабор.Отбор.Регистратор.Установить(Док.Ссылка);")
            body.append(f"\tЗ = Набор.Добавить(); З.Регистратор = Док.Ссылка; З.Период = {period};")
            for field, value in rec.items():
                if field == "Период":
                    continue
                # субконто проводки: {видСубконто_ref: значение_ref} → запись по индексу
                # (вид субконто): З.СубконтоДт[ВидСубконто] = Значение
                if field in ("СубконтоДт", "СубконтоКт") and isinstance(value, dict):
                    for kind_ref, val in value.items():
                        body.append(
                            f"\tЗ.{field}[{var_names[kind_ref]}] = {_bsl_value(val, var_names)};"
                        )
                    continue
                body.append(f"\tЗ.{field} = {_bsl_value(value, var_names)};")
            body.append("\tНабор.Записать();")
            body.append("")

    # — константы: единственное значение конфигурации (базовая валюта/организация)
    for name, value in (fixtures.get("constants") or {}).items():
        body.append(f"\tКонстанты.{name}.Установить({_bsl_value(value, var_names)});")
    if fixtures.get("constants"):
        body.append("")

    lines.append("Процедура СоздатьФикстуры() Экспорт")
    # объявление переменных не нужно — в BSL присваивание объявляет локальную
    lines += body if body else ["\t// фикстур нет"]
    lines.append("КонецПроцедуры")
    return "\n".join(lines) + "\n"
