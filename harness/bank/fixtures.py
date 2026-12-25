"""Проверка ссылок fixtures.yaml и синтетических данных нагрузки на схему ИБ."""

from harness.execute.onec.fixtures_gen import generate_fixtures_module
from harness.synthconfig.build_config import accounting_resources

# Раздел fixtures.yaml → раздел config_spec.yaml.
_OBJECTS = {
    "catalogs": "catalogs",
    "documents": "documents",
    "characteristics": "chart_of_characteristic_types",
    "accounts": "charts_of_accounts",
    "register_records": "accumulation_registers",
    "info_records": "information_registers",
    "info_register_records": "information_registers",
    "accounting_records": "accounting_registers",
    "constants": "constants",
}
_MOVEMENTS = {
    "register_records": "registers",
    "info_register_records": "info_registers",
    "accounting_records": "accounting_registers",
}
_REF_TYPES = {
    "catalogs": "СправочникСсылка",
    "documents": "ДокументСсылка",
    "characteristics": "ПланВидовХарактеристикСсылка",
    "accounts": "ПланСчетовСсылка",
}
_SYSTEM = {
    "catalogs": {"ref", "Код", "Наименование", "ПометкаУдаления", "isFolder", "parent", "owner"},
    "documents": {"ref", "Дата", "posted", "ПометкаУдаления"},
    "register_records": {"Период", "ВидДвижения", "registrar_ref"},
    "info_records": {"Период"},
    "info_register_records": {"Период"},
    "accounting_records": {"Период", "СчетДт", "СчетКт", "СубконтоДт", "СубконтоКт"},
}


def _check_value(value, field: dict, refs: dict, spec: dict, where: str) -> None:
    types = field.get("type", "Число")
    types = types if isinstance(types, list) else [types]
    # Строка в составном типе может быть обычным текстом.
    if not types or not all("Ссылка." in t for t in types):
        return
    if isinstance(value, str) and value.startswith("Перечисления."):
        _, name, member = value.split(".", 2)
        if f"ПеречислениеСсылка.{name}" in types and member in spec.get("enums", {}).get(name, []):
            return
    elif isinstance(value, str) and value.startswith("Справочники."):
        _, name, member = value.split(".", 2)
        predefined = spec.get("catalogs", {}).get(name, {}).get("predefined", [])
        if f"СправочникСсылка.{name}" in types and any(
            (p if isinstance(p, str) else p["name"]) == member for p in predefined
        ):
            return
    elif refs.get(value) in types:
        return
    raise ValueError(f"{where}: неизвестная или несовместимая ссылка {value!r}")


def _check_rows(section, name, rows, obj, refs, spec):
    fields = {**obj.get("attributes", {}), **obj.get("dimensions", {})}
    resources = obj.get("resources", {})
    fields.update(accounting_resources(resources) if section == "accounting_records" else resources)
    tables = obj.get("tabular_sections", {})
    for index, row in enumerate(rows, 1):
        where = f"{section}.{name}[{index}]"
        if section in _REF_TYPES:
            ref = row.get("ref")
            if not isinstance(ref, str) or not ref.strip():
                raise ValueError(f"{where}: требуется непустой ref")
            if ref in refs:
                raise ValueError(f"{where}: повторный ref {ref}")
            if section in {"catalogs", "accounts"} and "parent" in row:
                if refs.get(row["parent"]) != f"{_REF_TYPES[section]}.{name}":
                    raise ValueError(f"{where}.parent: родитель должен принадлежать {name}")
            if section == "catalogs" and "owner" in row:
                owners = {f"СправочникСсылка.{key}" for key in obj.get("owners", [])}
                if refs.get(row["owner"]) not in owners:
                    raise ValueError(f"{where}.owner: недопустимый владелец {row['owner']!r}")
            if section == "accounts":
                for kind in row.get("subconto", []):
                    if (
                        refs.get(kind)
                        != f"ПланВидовХарактеристикСсылка.{obj.get('ext_dimension_types')}"
                    ):
                        raise ValueError(f"{where}.subconto: недопустимый вид субконто {kind!r}")
            if section in ("characteristics", "accounts"):
                refs[ref] = f"{_REF_TYPES[section]}.{name}"
                continue
        if section == "register_records" and row.get("ВидДвижения", "Приход") not in {
            "Приход",
            "Расход",
        }:
            raise ValueError(f"{where}.ВидДвижения: ожидается Приход или Расход")
        for key, value in row.items():
            if section == "accounting_records" and key in ("СчетДт", "СчетКт"):
                expected = "ПланСчетовСсылка." + obj["chart_of_accounts"]
                _check_value(value, {"type": expected}, refs, spec, f"{where}.{key}")
                continue
            if key in _SYSTEM[section]:
                continue
            if key in tables:
                if not isinstance(value, list):
                    raise ValueError(f"{where}.{key}: ожидается список строк")
                for line in value:
                    for col, cell in line.items():
                        attrs = tables[key]["attributes"]
                        if col not in attrs:
                            raise ValueError(f"{where}.{key}: неизвестная колонка {col}")
                        _check_value(cell, attrs[col], refs, spec, f"{where}.{key}.{col}")
            elif key in fields:
                _check_value(value, fields[key], refs, spec, f"{where}.{key}")
            else:
                raise ValueError(f"{where}: неизвестное поле {key}")
        if section in _REF_TYPES:
            refs[ref] = f"{_REF_TYPES[section]}.{name}"


def check_fixtures(spec: dict, fixtures: dict) -> None:
    # Порядок создания ссылок тот же, что в generate_fixtures_module.
    unknown = fixtures.keys() - _OBJECTS.keys() - {"expected"}
    if unknown:
        raise ValueError(f"неизвестные разделы {sorted(unknown)}")
    refs = {}
    for section, group in _OBJECTS.items():
        objects = spec.get(group, {})
        for name, block in fixtures.get(section, {}).items():
            if name not in objects:
                raise ValueError(f"{section}.{name}: нет объекта в config_spec.yaml ({group})")
            obj = objects[name]
            if section == "constants":
                _check_value(block, obj, refs, spec, f"constants.{name}")
                continue
            if section in _MOVEMENTS:
                registrar = block["registrar"]
                doc = spec.get("documents", {}).get(registrar)
                if doc is None or name not in doc.get(_MOVEMENTS[section], []):
                    raise ValueError(f"{section}.{name}: недопустимый регистратор {registrar}")
                _check_rows(
                    section,
                    name,
                    block["records"],
                    obj,
                    {**refs, "$регистратор": f"ДокументСсылка.{registrar}"},
                    spec,
                )
            else:
                _check_rows(section, name, block, obj, refs, spec)
    # Генератор дополнительно проверяет порядок владельцев, даты и registrar_ref.
    generate_fixtures_module(fixtures)
