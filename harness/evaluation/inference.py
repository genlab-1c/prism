"""Проверка фактических маршрутов по журналу каждого решения."""

from collections import Counter

from harness.schemas.inference import InferenceProfile, reported_quantization
from harness.utils import diagnostics as diag

_GATEWAYS = {"openrouter", "aitunnel"}


def _profile(route, settings):
    profile = InferenceProfile.model_validate(route["inference_profile"])
    if (
        profile.reasoning_effort != route.get("reasoning_effort")
        or profile.metadata_max_tokens != settings.get("metadata_max_tokens")
        or profile.quantization != settings.get("quantization")
        or profile.gateway != route.get("provider")
        or profile.endpoint != settings.get("provider")
    ):
        raise ValueError("Профиль расходится с настройками маршрута")
    return profile


def _request_status(row, route, profile, limits):
    channel = profile.gateway if profile else route["adapter"]
    if row.get("channel") != channel:
        return "mismatch"
    if channel == "naparnik":
        # Публичный API сервиса не принимает имя внутренней модели и лимиты.
        return "direct"
    settings = limits if row["stage"] == "metadata" else route
    expected = {
        "requested_model": route["api_id"],
        "reasoning_effort": route.get("reasoning_effort"),
        "max_tokens": settings.get("max_tokens"),
        "temperature": settings.get("temperature"),
    }
    status = profile.check_call(row) if profile else "direct"
    if status == "mismatch":
        return status
    for field, value in expected.items():
        if field not in row or (value is not None and row[field] is None):
            status = "unverified"
        elif row[field] != value or isinstance(row[field], bool):
            return "mismatch"
    return status


def _check_trial(run, route, profile, limits, metadata, observations):
    """Сверяем запросы в порядке отправки. Отказ на поиске завершает испытание."""
    calls = run.get("api_requests") or []
    if (run.get("reasoning_effort") or None) != route.get("reasoning_effort"):
        return "mismatch"
    search_refusal = run.get("outcome") == "refused" and run.get("context_stop") == "refused"
    service = route["adapter"] == "naparnik"
    searches = []
    code = 0
    incomplete = False
    for row in calls:
        stage = row.get("stage")
        search = stage == "metadata"
        if stage not in ("metadata", "code") or (code and (search or not service)):
            return "mismatch"
        verdict = _request_status(row, route, profile, limits)
        if verdict == "mismatch":
            return verdict
        incomplete |= verdict == "unverified"
        if row.get("status") == 429 and row.get("before_generation") is True:
            if any(
                row.get(k)
                for k in ("cost_usd", "cost_rub", "tokens_input", "tokens_output", "finish_reason")
            ):
                return "mismatch"
            continue
        if row.get("status") != 200:
            incomplete = True
            continue
        if search:
            searches.append(row)
        else:
            code += 1
        # Алиас в ответе нельзя автоматически считать подтверждением другого API ID.
        if row.get("reported_model") and row["reported_model"] != route["api_id"]:
            incomplete = True
            continue
        if verdict == "unverified":
            continue
        for field in ("provider", "quantization", "model_version", "reported_model"):
            value = row.get(field)
            if isinstance(value, str) and value.strip():
                if field == "provider":
                    value = value.strip().casefold()
                if field == "quantization":
                    value = reported_quantization(value)
                if value and observations.setdefault(field, value) != value:
                    return "mismatch"

    if search_refusal and code:
        return "mismatch"
    if incomplete or (metadata and not searches) or (not search_refusal and not code):
        return "unverified"
    trace = [
        e
        for e in run.get("context_trace") or []
        if e.get("kind") == "model" and e.get("success", True)
    ]
    if service:
        # Внутренние инструменты сервиса могут занимать несколько HTTP-вызовов.
        if metadata and not 0 < len(trace) <= len(searches):
            return "unverified"
    else:
        if len(trace) != len(searches):
            return "unverified"
        for event, call in zip(trace, searches, strict=True):
            if any(event.get(k) != call.get(k) for k in ("request_id", "provider")):
                return "mismatch"
    if "rounds" in limits and len(trace) > limits["rounds"]:
        return "mismatch"
    if "structures" in limits and len(set(run.get("context_objects") or [])) > limits["structures"]:
        return "mismatch"
    return "verified" if profile else "direct"


def audit_routes(experiment: dict, *, require_metadata: bool = False) -> dict[str, int]:
    """Повторно сверяем первичные свидетельства, включая ещё не оценённые попытки."""
    counts = Counter()
    audit = experiment.get("audit") or {}
    plans = {}
    for key, route in (audit.get("generation_routes") or {}).items():
        address = f"{route.get('model')}@{route.get('provider')}"
        plans[key if key == address else route.get("api_id")] = route
    prompt = experiment.get("prompt_profile") or {}
    limits = (prompt.get("context") or {}).get("limits") or {}
    observations = {}
    for pair in experiment["task_results"]:
        route = pair.get("route") or {}
        mid = pair["model_id"]
        expected = plans.get(mid)
        n = len(pair["runs"])
        gateway = any(item.get("provider") in _GATEWAYS for item in (route, expected or {}))
        if not expected and mid == "mock/echo" and not route:
            continue
        if not expected and not gateway and not audit.get("planned_runs"):
            continue  # Архив до введения планов маршрутизации.
        if not expected or not route or (gateway and not route.get("inference_profile")):
            counts["unverified"] += n
            continue
        if not all(
            route.get(k) is not None for k in ("api_id", "adapter", "temperature", "max_tokens")
        ):
            counts["unverified"] += n
            continue
        if route != expected:
            counts["mismatch"] += n
            continue
        profile = None
        if gateway:
            try:
                profile = _profile(route, audit.get("route") or {})
            except ValueError:
                counts["mismatch"] += n
                continue
        elif audit.get("route") or route.get("inference_profile"):
            counts["mismatch"] += n
            continue
        search_limits = dict(limits)
        if profile:
            search_limits.update(max_tokens=profile.metadata_max_tokens, temperature=0)
        for run in pair["runs"]:
            frozen = observations.setdefault(mid, {}).copy()
            status = _check_trial(
                run,
                route,
                profile,
                search_limits,
                require_metadata
                or experiment.get("category") == "B"
                or bool(run.get("context_trace")),
                frozen,
            )
            if status in ("direct", "verified"):
                observations[mid] = frozen
            counts[status] += 1
    for status in ("mismatch", "unverified"):
        if counts.get(status):
            diag.log.warning("route_" + status, extra={"count": counts[status]})
    return dict(counts)


def require_verified_routes(experiment, catalog, *, core_context=None, model_params=None):
    """Для прямого API проверяем наблюдаемый запрос, для шлюза также исполнителя."""
    audit = experiment["audit"]
    plans = audit.get("generation_routes") or {}
    controlled = set()
    identities = set()
    if set(plans) - set(audit["planned_runs"]):
        raise ValueError("Лишние маршруты в плане инференса")
    for key in audit["planned_runs"]:
        if key == "mock":
            continue
        entry = catalog[key]
        if entry.model_key in identities:
            raise ValueError("Разные маршруты одной модели требуют отдельных экспериментов")
        identities.add(entry.model_key)
        controlled.add(entry.id)
        route = plans.get(key) or {}
        gateway = entry.provider in _GATEWAYS
        identity = entry.route_snapshot()
        if model_params is not None and (
            route.get("capabilities") != entry.capabilities
            or any(route.get(k) != model_params[key][k] for k in ("temperature", "max_tokens"))
        ):
            raise ValueError(f"{key}: изменился маршрут или параметры Core")
        if (
            (gateway and not route.get("inference_profile"))
            or any(
                route.get(k) != v
                for k, v in identity.items()
                if not gateway or k != "reasoning_effort"
            )
            or route.get("max_tokens") is None
            or route.get("temperature") is None
        ):
            raise ValueError(f"{key}: отсутствует или изменён профиль инференса")
    if not controlled:
        return
    if core_context is not None:
        prompt = experiment.get("prompt_profile") or {}
        limit = core_context.limits.max_tokens
        if (
            audit.get("limits")
            != core_context.limits.model_dump(exclude={"temperature", "max_tokens"})
            or prompt.get("context") != core_context.model_dump()
            or prompt.get("metadata_max_tokens") != limit
            or (audit.get("route") or {}).get("metadata_max_tokens", limit) != limit
        ):
            raise ValueError("Профиль поиска не соответствует условиям Core")
    pairs = [p for p in experiment["task_results"] if p["model_id"] in controlled]
    if any(not p.get("runs") for p in pairs):
        raise ValueError("Нет попыток для проверки профиля инференса")
    n = sum(len(p["runs"]) for p in pairs)
    counts = audit_routes({**experiment, "task_results": pairs}, require_metadata=True)
    if (
        {p["model_id"] for p in pairs} != controlled
        or not n
        or counts.get("verified", 0) + counts.get("direct", 0) != n
    ):
        raise ValueError(f"Профиль инференса не подтверждён для всех попыток: {counts}")
