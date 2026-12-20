"""Агрегаты для карточки модели. Только счётчики и численные параметры."""

import math
from collections import Counter
from statistics import median

from harness.report.open_details import _TOOLS, outcome_of


def _numbers(rows, key):
    values = [r.get(key) for r in rows]
    if values and all(type(v) in (float, int) and math.isfinite(v) and v >= 0 for v in values):
        return values
    return []


def _total(rows, key):
    values = _numbers(rows, key)
    return round(sum(values), 12) if values else None


def _fixed(rows, key):
    values = set(_numbers(rows, key))
    return values.pop() if len(values) == 1 else None


def _stage(calls):
    return {
        "requests": len(calls),
        "input": _total(calls, "tokens_input"),
        "output": _total(calls, "tokens_output"),
        "cached": _total(calls, "tokens_cached"),
        "reasoning": _total(calls, "reasoning_tokens"),
        "usd": _total(calls, "cost_usd"),
        "seconds": _total(calls, "elapsed_s"),
        "limit": _fixed(calls, "max_tokens"),
    }


def model_stats(pairs, limits):
    outcomes = Counter()
    answers = []
    tests = Counter(passed=0, total=0, attempts=0)
    for answers_for_task, evaluations in pairs:
        by_index = {e["run_index"]: e for e in evaluations}
        for answer in answers_for_task:
            evaluation = by_index[answer["run_index"]]
            outcomes[outcome_of(answer, evaluation)] += 1
            # Исходные функциональные проверки, без дополнительной проверки блокировки M.
            m = evaluation["detail"].get("M") or {}
            total, passed = m.get("total"), m.get("passed")
            if type(total) is int and total > 0:
                if type(passed) is not int or not 0 <= passed <= total:
                    raise ValueError("Некорректные счётчики функциональных тестов")
                tests.update(passed=passed, total=total, attempts=1)
            answers.append(answer)
    calls = [c for a in answers for c in a.get("api_requests") or [] if c.get("status") == 200]
    stops = ("no_calls", "round_limit", "object_limit", "finish_research")
    trace = [e for a in answers for e in a.get("context_trace") or []]
    tools = [e for e in trace if isinstance(e, dict) and e.get("kind") == "tool"]
    times = [
        a + b
        for a, b in zip(
            _numbers(answers, "elapsed_time"),
            _numbers(answers, "context_elapsed_time"),
            strict=False,
        )
    ]
    fingerprints = [a.get("system_fingerprint") for a in answers]
    return {
        "outcomes": dict(outcomes),
        "tests": dict(tests),
        "stages": {
            stage: _stage([c for c in calls if c.get("stage") == stage])
            for stage in ("metadata", "code")
        },
        "verified": sum(c.get("route_status") == "verified" for c in calls),
        "fingerprints": len(set(fingerprints))
        if all(isinstance(v, str) and v for v in fingerprints)
        else None,
        "seed": _fixed(answers, "seed"),
        "median_seconds": round(median(times), 3) if times else None,
        "search": {
            "limits": {k: _fixed([limits], k) for k in ("rounds", "structures")},
            "stops": dict(
                Counter(
                    a.get("context_stop") if a.get("context_stop") in stops else "other"
                    for a in answers
                )
            ),
            "tools": dict(
                Counter(e["name"] if e.get("name") in _TOOLS else "other" for e in tools)
            ),
            "repeats": sum(bool(e.get("duplicate")) for e in tools),
            "objects": sum(len(a["context_objects"]) for a in answers)
            if all(isinstance(a.get("context_objects"), list) for a in answers)
            else None,
        },
    }
