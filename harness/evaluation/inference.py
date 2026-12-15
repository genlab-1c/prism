"""Проверка фактических маршрутов по журналу каждого решения."""

from collections import Counter

from harness.schemas.inference import InferenceProfile
from harness.utils import diagnostics as diag


def audit_routes(experiment: dict, *, require_metadata: bool = False) -> dict[str, int]:
    """Повторно сверяем первичные свидетельства, включая ещё не оценённые попытки."""

    counts = Counter()
    audit = experiment.get("audit") or {}
    plans = {}
    for key, route in (audit.get("generation_routes") or {}).items():
        address = f"{route.get('model')}@{route.get('provider')}"
        plans[key if key == address else route.get("api_id")] = route
    variants = {}
    precisions = {}
    for pair in experiment["task_results"]:
        route = pair.get("route") or {}
        mid = pair["model_id"]
        expected = plans.get(mid)
        declared = route.get("inference_profile")
        n = len(pair["runs"])
        if not (declared or (expected or {}).get("inference_profile")):
            if audit.get("route") or any(
                item.get("provider") in {"openrouter", "aitunnel"}
                for item in (route, expected or {})
            ):
                counts["unverified"] += n
            continue
        if not expected or not route:
            counts["unverified"] += n
            continue
        if route != expected or not declared:
            counts["mismatch"] += n
            continue
        try:
            profile = InferenceProfile.model_validate(declared)
        except ValueError:
            counts["mismatch"] += n
            continue
        settings = audit.get("route") or {}
        if (
            profile.reasoning_effort != route.get("reasoning_effort")
            or profile.metadata_max_tokens != (settings.get("metadata_max_tokens") or 4096)
            or profile.quantization != settings.get("quantization")
            or profile.gateway != route.get("provider")
            or profile.endpoint != settings.get("provider")
        ):
            counts["mismatch"] += n
            continue
        for run in pair["runs"]:
            calls = run.get("api_requests") or []
            status = profile.check_run(
                calls,
                search_refusal=run.get("outcome") == "refused"
                and run.get("context_stop") == "refused",
                metadata=require_metadata
                or bool(
                    audit.get("limits")
                    or run.get("context_trace")
                    or run.get("context_tokens_total")
                ),
            )
            for call in calls:
                actual = call.get("provider")
                if call.get("status") != 200:
                    continue
                precision = call.get("quantization")
                if precision and precisions.setdefault(mid, precision) != precision:
                    status = "mismatch"
                if profile.status(actual, precision) == "verified":
                    variant = actual.strip().casefold()
                    if variants.setdefault(mid, variant) != variant:
                        status = "mismatch"
            recorded = sum(
                1
                for e in run.get("context_trace") or []
                if e.get("kind") == "model" and e.get("success", True)
            )
            observed = sum(
                1 for c in calls if c.get("stage") == "metadata" and c.get("status") == 200
            )
            if status == "verified" and (
                recorded > observed or (require_metadata and not recorded)
            ):
                status = "unverified"
            if any(
                row.get("stage") == "code"
                and row.get("status") == 200
                and (
                    row.get("max_tokens") != route.get("max_tokens")
                    or row.get("temperature") != route.get("temperature")
                )
                for row in calls
            ):
                status = "mismatch"
            counts[status] += 1
    for status in ("mismatch", "unverified"):
        if counts.get(status):
            diag.log.warning("route_" + status, extra={"count": counts[status]})
    return dict(counts)


def require_verified_routes(experiment, catalog):
    """Проверяем все попытки агрегаторов до экспорта, даже при удалённом журнале."""
    audit = experiment["audit"]
    plans = audit.get("generation_routes") or {}
    controlled = set()
    if set(plans) - set(audit["planned_runs"]):
        raise ValueError("Лишние маршруты в плане инференса")
    for key in audit["planned_runs"]:
        if key == "mock":
            continue
        entry = catalog[key]
        if entry.provider not in {"openrouter", "aitunnel"}:
            continue
        controlled.add(entry.id)
        route = plans.get(key) or {}
        identity = entry.route_snapshot()
        if (
            not route.get("inference_profile")
            or any(route.get(k) != v for k, v in identity.items() if k != "reasoning_effort")
            or route.get("max_tokens") is None
            or route.get("temperature") is None
        ):
            raise ValueError(f"{key}: отсутствует или изменён профиль инференса")
    if not controlled:
        return
    pairs = [p for p in experiment["task_results"] if p["model_id"] in controlled]
    n = sum(len(p["runs"]) for p in pairs)
    counts = audit_routes({**experiment, "task_results": pairs}, require_metadata=True)
    if not n or counts.get("verified", 0) != n:
        raise ValueError(f"Профиль инференса не подтверждён для всех попыток: {counts}")
