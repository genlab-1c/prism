"""Эксперимент A₂. Один ответ инструмента на пакет, лимиты по объектам."""

from __future__ import annotations

from dataclasses import dataclass, field

from .spec_provider import SpecMetadataProvider

BATCH = "get_object_structures"


def _normalize(text: str) -> str:
    return "".join(text.casefold().replace("ё", "е").split())


class BatchSpecProvider(SpecMetadataProvider):
    """Поиск по имени, затем по полям без автоматического выбора объекта."""

    @staticmethod
    def _fields(spec):
        for key in ("attributes", "dimensions", "resources", "tabular_sections"):
            yield from spec.get(key) or {}
        for table in (spec.get("tabular_sections") or {}).values():
            yield from (table or {}).get("attributes") or {}

    def _resolve(self, name):
        exact = super()._resolve(name)
        if exact:
            return exact
        query = _normalize(name)
        matches = [
            item
            for full, item in self._index.items()
            if _normalize(full if "." in query else item[1]) == query
        ]
        return matches[0] if len(matches) == 1 else None

    def _search(self, query: str) -> str:
        q = _normalize(query)
        if not q:
            return "(пустой запрос)"
        hits = [
            full
            for full, (_, obj) in self._index.items()
            if q in _normalize(full if "." in q else obj)
        ]
        if hits:
            return "\n".join(sorted(hits))
        if "." not in q:
            fields = [
                full
                for full, (section, obj) in self._index.items()
                # Перечисление хранит список значений, полей у него нет.
                if section != "enums"
                and any(
                    q in _normalize(field) for field in self._fields(self.spec[section][obj] or {})
                )
            ]
            if fields:
                return "Совпадения в полях объектов\n" + "\n".join(sorted(fields))
        return "(ничего не найдено, уточните имя)"

    def research_tools(self, limit: int) -> list[dict]:
        tools = [t for t in super().tools() if t["function"]["name"] != "get_object_structure"]
        for tool in tools:
            fn = tool["function"]
            if fn["name"] == "list_objects":
                fn["description"] = "Список Тип.Имя с фильтром по типу."
                fn["parameters"]["properties"]["kind"].pop("description", None)
            elif fn["name"] == "search_objects":
                fn["parameters"]["properties"]["query"].pop("description", None)
                fn["description"] = (
                    "Подстрока имени или Тип.Имя. Если имён нет, ищет по полям. Регистр, пробелы и е/ё не различаются."
                )
        for name, description, properties, required in [
            (
                BATCH,
                "Структуры по Тип.Имя или уникальному имени. finish=true завершает поиск при успехе.",
                {
                    "names": {
                        "type": "array",
                        "items": {"type": "string", "minLength": 1},
                        "minItems": 1,
                        "maxItems": limit,
                    },
                    "finish": {"type": "boolean"},
                },
                ["names"],
            ),
            ("finish_research", "Завершить поиск.", {}, []),
        ]:
            tools.append(
                {
                    "type": "function",
                    "function": {
                        "name": name,
                        "description": description,
                        "parameters": {
                            "type": "object",
                            "properties": properties,
                            "required": required,
                            "additionalProperties": False,
                        },
                    },
                }
            )
        return tools

    def call(self, name: str, arguments: dict) -> str:
        key = {"search_objects": "query", "list_objects": "kind"}.get(name)
        if not key:
            return f"неизвестный инструмент: {name}"
        if key in arguments and not isinstance(arguments[key], str):
            return f"Ожидается строка {key}"
        return super().call(name, arguments)

    def load_batch(
        self, args: dict, collected: list[str], loaded: list[str], limit: int, max_chars: int
    ) -> BatchResult:
        names = args.get("names")
        finish = args.get("finish", False)
        if (
            not isinstance(names, list)
            or not 1 <= len(names) <= limit
            or not all(isinstance(n, str) and n.strip() for n in names)
            or not isinstance(finish, bool)
            or args.keys() - {"names", "finish"}
        ):
            return BatchResult(
                f"Ожидается names из 1–{limit} имён и необязательный логический finish."
            )
        items = []
        parts = []
        ok = True
        stop = ""
        for name in names:
            text = self._structure(name)
            item = {"name": name}
            if self._resolve(name) is None:
                ok = False
                item["missing"] = True
            elif text in collected:
                item["duplicate"] = True
                text = "Уже загружено: " + text.splitlines()[0]
            elif len("\n\n---\n\n".join([*collected, text])) > max_chars:
                stop = "character_limit"
                text = "Превышен лимит контекста"
                item["skipped"] = True
            else:
                collected.append(text)
                canonical = text.splitlines()[0]
                loaded.append(canonical)
                item["object"] = canonical
                if len(loaded) >= limit:
                    stop = "object_limit"
            items.append(item)
            parts.append(text)
            if stop:
                break
        if not stop and finish and ok:
            stop = "finish_research"
        return BatchResult("\n\n---\n\n".join(parts), items, stop)


@dataclass
class BatchResult:
    text: str
    items: list[dict] = field(default_factory=list)
    stop: str = ""
