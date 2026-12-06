"""Провайдер метаданных поверх синтетического спека задачи (config_spec).

В процессе, без живой 1С: читает тот же YAML, что и генератор базы (synthconfig),
и отвечает на инструменты навигации. Раздувание спека дистракторами (стог сена) —
ответственность вызывающего: сюда передаётся уже итоговый спек.

Инструменты (как у разработчика, исследующего конфигурацию):
  list_objects(kind?)          — перечень «Тип.Имя» (опц. фильтр по типу)
  search_objects(query)        — поиск объектов по подстроке имени
  get_object_structure(name)   — полная структура одного объекта
"""

from __future__ import annotations

from harness.synthconfig.build_config import accounting_resources

from .base import MetadataProvider

# секция спека → русский тип объекта (как его называет 1С и ожидает модель)
_KINDS = {
    "catalogs": "Справочник",
    "documents": "Документ",
    "accumulation_registers": "РегистрНакопления",
    "information_registers": "РегистрСведений",
    "charts_of_accounts": "ПланСчетов",
    "accounting_registers": "РегистрБухгалтерии",
    "chart_of_characteristic_types": "ПланВидовХарактеристик",
    "constants": "Константа",
    "enums": "Перечисление",
}


def _fmt_type(spec: dict) -> str:
    t = spec.get("type", "Число")
    if isinstance(t, list):
        return "составной: " + ", ".join(_fmt_type({**spec, "type": item}) for item in t)
    if t == "Число":
        return f"Число {spec.get('length', 15)}.{spec.get('precision', 0)}"
    if t == "Строка":
        return f"Строка {spec.get('length', 100)}"
    return t  # СправочникСсылка.X / ДокументСсылка.X / Дата


def _fields(title: str, items: dict) -> list[str]:
    if not items:
        return []
    return [f"  {title}: " + ", ".join(f"{n} ({_fmt_type(s)})" for n, s in items.items())]


class SpecMetadataProvider(MetadataProvider):
    def __init__(self, spec: dict):
        self.spec = spec or {}
        self._index = {
            f"{kind}.{obj}": (section, obj)
            for section, kind in _KINDS.items()
            for obj in self.spec.get(section) or {}
        }

    # ── инструменты ──────────────────────────────────────────────────────────
    def tools(self) -> list[dict]:
        kinds = list(_KINDS.values())
        return [
            {
                "type": "function",
                "function": {
                    "name": "list_objects",
                    "description": "Список объектов метаданных конфигурации в виде «Тип.Имя».",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "kind": {
                                "type": "string",
                                "enum": kinds,
                                "description": "тип объекта (необязательно)",
                            }
                        },
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "search_objects",
                    "description": "Найти объекты метаданных по подстроке имени.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {"type": "string", "description": "часть имени объекта"}
                        },
                        "required": ["query"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "get_object_structure",
                    "description": "Полная структура объекта: измерения/ресурсы/реквизиты/табличные части.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string", "description": "имя объекта или «Тип.Имя»"}
                        },
                        "required": ["name"],
                    },
                },
            },
        ]

    def call(self, name: str, arguments: dict) -> str:
        args = arguments or {}
        if name == "list_objects":
            return self._list(args.get("kind"))
        if name == "search_objects":
            return self._search(args.get("query", ""))
        if name == "get_object_structure":
            return self._structure(args.get("name", ""))
        return f"неизвестный инструмент: {name}"

    # ── реализация инструментов ────────────────────────────────────────────────
    def _list(self, kind: str | None) -> str:
        lines = []
        for section, type_name in _KINDS.items():
            if kind and kind != type_name:
                continue
            for obj_name in self.spec.get(section) or {}:
                lines.append(f"{type_name}.{obj_name}")
        return "\n".join(lines) if lines else "(объектов нет)"

    def _search(self, query: str) -> str:
        q = (query or "").strip().lower()
        if not q:
            return "(пустой запрос)"
        hits = [full for full, (_, obj) in self._index.items() if q in obj.lower()]
        return "\n".join(sorted(hits)) if hits else f"(ничего не найдено по «{query}»)"

    def _resolve(self, name: str) -> tuple[str, str] | None:
        if "." in name:
            return self._index.get(name)
        matches = [item for item in self._index.values() if item[1] == name]
        return matches[0] if len(matches) == 1 else None

    def _structure(self, name: str) -> str:
        resolved = self._resolve(name)
        if resolved is None:
            return f"объект «{name}» не найден в конфигурации"
        section, obj = resolved
        type_name = _KINDS[section]
        s = self.spec[section][obj]
        out = [f"{type_name}.{obj}"]

        if section == "catalogs":
            hier = (
                "иерархический (группы и элементы)" if s.get("hierarchical") else "не иерархический"
            )
            out.append(f"  {hier}")
            if s.get("predefined"):
                names = [v if isinstance(v, str) else v["name"] for v in s["predefined"]]
                out.append(f"  предопределённые в метаданных: {', '.join(names)}")
            if s.get("owners"):
                out.append(f"  подчинён: {', '.join(s['owners'])} (поле Владелец)")

        if section in ("catalogs", "documents"):
            out += _fields("реквизиты", s.get("attributes") or {})
            for ts, ts_spec in (s.get("tabular_sections") or {}).items():
                cols = ", ".join(
                    f"{n} ({_fmt_type(t)})" for n, t in (ts_spec.get("attributes") or {}).items()
                )
                out.append(f"  табличная часть {ts}: {cols}")

        if section == "documents":
            if s.get("registers"):
                out.append(f"  движения по регистрам: {', '.join(s['registers'])}")
            if s.get("info_registers"):
                out.append(f"  движения по регистрам сведений: {', '.join(s['info_registers'])}")
            if s.get("accounting_registers"):
                out.append(
                    f"  проводки по регистрам бухгалтерии: {', '.join(s['accounting_registers'])}"
                )
        elif section == "accumulation_registers":
            kind = "остатки" if s.get("register_type", "Balance") == "Balance" else "обороты"
            out.append(f"  вид: {kind}")
            out += _fields("измерения", s.get("dimensions") or {})
            out += _fields("ресурсы", s.get("resources") or {})
        elif section == "information_registers":
            period = s.get("periodicity", "Day")
            mode = (
                "подчинён регистратору"
                if s.get("write_mode") == "RecorderSubordinate"
                else "независимый"
            )
            frequency = (
                "непериодический" if period == "Nonperiodical" else f"периодический: {period}"
            )
            out.append(f"  {frequency}, {mode}")
            out += _fields("измерения", s.get("dimensions") or {})
            out += _fields("ресурсы", s.get("resources") or {})
        elif section == "charts_of_accounts":
            if s.get("ext_dimension_types"):
                out.append(
                    f"  субконто (аналитика): ПланВидовХарактеристик.{s['ext_dimension_types']}, "
                    f"до {s.get('max_ext_dimension_count', 3)} видов"
                )
            else:
                out.append("  без субконто")
            out.append(
                "  стандартные реквизиты счёта: Код, Наименование, "
                "Вид (ВидСчета: Активный/Пассивный/АктивноПассивный)"
            )
        elif section == "accounting_registers":
            corr = (
                "с корреспонденцией (поля СчетДт, СчетКт)"
                if s.get("correspondence", True)
                else "без корреспонденции (поле Счет)"
            )
            out.append(f"  план счетов: {s['chart_of_accounts']}; {corr}")
            out += _fields("измерения", s.get("dimensions") or {})
            out += _fields("ресурсы", accounting_resources(s.get("resources")))
            coa = (self.spec.get("charts_of_accounts") or {}).get(s["chart_of_accounts"]) or {}
            if coa.get("ext_dimension_types"):
                fields = "СубконтоДт, СубконтоКт" if s.get("correspondence", True) else "Субконто"
                out.append(f"  аналитика записи: {fields}")
        elif section == "chart_of_characteristic_types":
            out.append("  тип значения характеристики: " + ", ".join(s.get("value_types") or []))
        elif section == "constants":
            out.append(f"  значение: {_fmt_type(s)}")
        elif section == "enums":
            out.append("  значения: " + ", ".join(s if isinstance(s, list) else []))

        return "\n".join(out)
