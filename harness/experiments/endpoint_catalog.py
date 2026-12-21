"""Снимок заявленного квантования. Для подтверждения маршрута не используется."""

import json
import re
from datetime import UTC, datetime

import requests

from harness.utils.json_io import write_json_atomic

_LABELS = {"int4", "int8", "fp4", "fp6", "fp8", "fp16", "bf16", "fp32", "nvfp4", "mxfp4", "mxfp8"}


def advertised(endpoints, endpoint):
    """При разных вариантах или неполных сведениях нельзя выбрать один формат."""
    name = endpoint.casefold()
    labels = set()
    for entry in endpoints:
        if not isinstance(entry, dict):
            continue
        tag = str(entry.get("tag", "")).casefold()
        if tag == name or tag.startswith(name + "/"):
            labels.add(str(entry.get("quantization", "")).casefold())
    if len(labels) == 1 and labels <= _LABELS:
        return labels.pop()
    return None


def capture(folder, header):
    routes = (header.get("audit") or {}).get("generation_routes", {})
    rows = {}
    for key, route in routes.items():
        profile = route.get("inference_profile") or {}
        model = route.get("api_id", "")
        endpoint = profile.get("endpoint")
        if (
            profile.get("gateway") != "openrouter"
            or not endpoint
            or not re.fullmatch(r"[\w.-]+/[\w.-]+", model)
        ):
            continue
        # Запрос без ключей, системных прокси, тела эксперимента и редиректов.
        try:
            with requests.Session() as session:
                session.trust_env = False
                response = session.get(
                    f"https://openrouter.ai/api/v1/models/{model}/endpoints",
                    allow_redirects=False,
                    timeout=(2, 3),
                )
                if response.status_code != 200:
                    continue
                data = response.json()["data"]
                if data["id"] != model:
                    continue
                value = advertised(data["endpoints"], endpoint)
        except (requests.RequestException, ValueError, TypeError, KeyError):
            continue
        if value:
            rows[key] = dict(
                api_id=model,
                endpoint=endpoint,
                advertised_quantization=value,
                captured_at=datetime.now(UTC).isoformat(),
            )
    if rows:
        write_json_atomic(folder / "endpoint-catalog", rows)


def public_entry(folder, key, route):
    path = folder / "endpoint-catalog"
    if folder.is_symlink() or path.is_symlink() or not path.is_file():
        return {}
    row = json.loads(path.read_text(encoding="utf-8")).get(key, {})
    value = row.get("advertised_quantization")
    if (
        value not in _LABELS
        or route.get("provider") != "openrouter"
        or row.get("api_id") != route.get("api_id")
        or row.get("endpoint") != (route.get("inference_profile") or {}).get("endpoint")
    ):
        return {}
    return {
        "advertised_quantization": value,
        "catalog_date": datetime.fromisoformat(row["captured_at"]).date().isoformat(),
    }
