"""Сборка маршрутов из реестров. Используется также витриной без зависимостей."""

import re
from urllib.parse import urlsplit


def access_channel(adapter, endpoint):
    if adapter == "openai_compat" and urlsplit(endpoint or "").hostname == "api.aitunnel.ru":
        return "aitunnel"
    return adapter


def compile_catalog(models, providers, routes):
    """Старые ключи контрольных точек и ID оценок сохраняются только для совместимости."""
    if not models or set(routes) != set(models):
        raise ValueError("Состав моделей и маршрутов расходится")
    for key in (*models, *providers):
        if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]*", key):
            raise ValueError(f"Недопустимый ключ каталога: {key}")
    entries = {}
    seen = set()
    targets = {}
    labels = set()
    for model_key, model in models.items():
        name = model["name"]
        if (
            not name.strip()
            or name != name.strip()
            or name.casefold() in seen
            or model["type"] not in ("llm", "agent", "api")
        ):
            raise ValueError(f"Некорректная или повторная модель: {model_key}")
        seen.add(name.casefold())
        if not routes[model_key]:
            raise ValueError(f"Для {model_key} отсутствуют маршруты")
        for provider, route in routes[model_key].items():
            if provider not in providers:
                raise ValueError(f"Неизвестный провайдер {provider}")
            spec = providers[provider]
            hosting = spec["hosting"]
            if hosting not in ("cloud", "local", "self-hosted"):
                raise ValueError(f"Неизвестный тип размещения: {hosting}")
            address = f"{model_key}@{provider}"
            key = route.get("legacy_key", address)
            if key in entries or (
                key != address
                and (key in models and key != model_key or not re.fullmatch(r"[\w.-]+", key))
            ):
                raise ValueError(f"Конфликт ключа маршрута: {key}")
            api_id = route["api_id"]
            if not api_id.strip() or api_id != api_id.strip():
                raise ValueError(f"Нет API ID для {address}")
            target = (provider, api_id)
            if targets.setdefault(target, address) != address:
                raise ValueError(f"Повтор API ID у {provider}: {api_id}")
            adapter = route.get("adapter", spec["adapter"])
            if adapter in ("openai_compat", "kimi_code"):
                url = urlsplit(spec.get("endpoint") or "")
                if (
                    not url.hostname
                    or url.scheme not in ("http", "https")
                    or url.username is not None
                    or url.query
                    or url.fragment
                ):
                    raise ValueError(f"Некорректный endpoint для {address}")
            elif hosting != "cloud" or spec.get("endpoint"):
                raise ValueError(
                    f"Адаптер {adapter} не поддерживает произвольный endpoint для {address}"
                )
            inference = route.get("inference", {})
            if hosting != "cloud" and not inference.get("engine"):
                raise ValueError(f"Укажите движок инференса для {address}")
            entries[key] = dict(
                model_key=model_key,
                provider=provider,
                provider_name=spec["name"],
                hosting=hosting,
                model_type=model["type"],
                model_name=name,
                api_id=api_id,
                id=api_id if "legacy_key" in route else address,
                name=route.get(
                    "legacy_name",
                    f"{name} ({spec['name']})" if "legacy_key" not in route else name,
                ),
                vendor=model["vendor"],
                weights=model.get("weights"),
                released=model.get("released"),
                capabilities=route["capabilities"],
                inference=inference,
                access=dict(
                    adapter=adapter,
                    endpoint=spec.get("endpoint"),
                    reasoning_effort=route.get("reasoning_effort"),
                ),
            )
            label = entries[key]["name"].strip().casefold()
            if not label or label in labels:
                raise ValueError(f"Неоднозначное имя маршрута: {address}")
            labels.add(label)
    return entries


def resolve_keys(models, keys, provider=None):
    """Не подменять явно запрошенный маршрут и не выбирать произвольный платный канал."""
    chosen = []
    for token in keys:
        choices = [
            k
            for k, m in models.items()
            if token in (m.model_key, f"{m.model_key}@{m.provider}")
            and (not provider or m.provider == provider)
        ]
        if not choices and token in models and (not provider or models[token].provider == provider):
            choices = [token]
        if len(choices) > 1:
            options = ", ".join(models[k].provider for k in choices)
            raise ValueError(f"{token}: укажите --provider ({options})")
        if not choices:
            raise ValueError(
                f"Нет маршрута для {token} через {provider or 'доступные каналы'}. См. prism models"
            )
        if choices[0] in chosen:
            raise ValueError(f"Повтор маршрута для {token}")
        chosen.append(choices[0])
    return chosen


class CatalogIndex:
    def __init__(self, models):
        self.by_id = {}
        self.by_name = {}
        for m in models.values():
            key = m["model_key"]
            if m["id"] in self.by_id:
                raise ValueError(f"Дубль ID результата: {m['id']}")
            self.by_id[m["id"]] = key
            for name in (m["name"], m["model_name"]):
                if self.by_name.setdefault(name.casefold(), key) != key:
                    raise ValueError(f"Дубль имени в каталоге: {name}")

    def check_publication(self, rows):
        """Старый ID мог исчезнуть из каталога, но остаться в архивном эксперименте."""
        names = {}
        identities = {}
        for name, result_id in rows:
            by_name = self.by_name.get(name.casefold())
            by_id = self.by_id.get(result_id)
            if by_name and by_id and by_name != by_id:
                raise ValueError(f"{name}: имя и ID указывают на разные модели")
            key = by_name or by_id or name.casefold()
            if identities.setdefault(name, key) != key:
                raise ValueError(f"{name}: разные модели под одним именем")
            previous = names.setdefault(key, name)
            if previous != name:
                raise ValueError(
                    f"Две строки одной модели: {previous} и {name}. Выберите один источник."
                )
