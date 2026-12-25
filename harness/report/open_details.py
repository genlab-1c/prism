"""Материалы открытых задач для карточек. Сырые журналы остаются у оператора."""

import hashlib
import json
import math
import re
from collections import defaultdict

from harness.score.acceptance import accepted
from harness.utils.bsl import extract_code

_TOOLS = {
    "list_objects": ("kind",),
    "search_objects": ("query", "kind"),
    "get_object_structure": ("name",),
    "get_object_structures": ("names", "finish"),
    "finish_research": (),
}
_USAGE = (
    "context_tokens_input",
    "context_tokens_output",
    "context_elapsed_time",
    "tokens_input",
    "tokens_output",
    "elapsed_time",
)


def _pick(data, fields):
    return {k: data[k] for k in fields if k in data}


def _trace(events):
    for event in events:
        common = _pick(event, ("iteration", "kind", "elapsed_time"))
        if event.get("kind") == "model":
            yield common | _pick(event, ("tokens_input", "tokens_output", "finish_reason"))
        elif event.get("kind") == "tool" and event.get("name") in _TOOLS:
            name = event["name"]
            args = event.get("arguments") or {}
            yield {
                **common,
                "name": name,
                "arguments": _pick(args, _TOOLS[name]) if isinstance(args, dict) else {},
                "result": event.get("result") if isinstance(event.get("result"), str) else None,
                "duplicate": bool(event.get("duplicate")),
            }


def _errors(log):
    # Из журнала берём только сообщения модуля кандидата. Не переносим вывод раннера.
    grouped = defaultdict(list)
    for part in re.split(r";(?=\s*тест\d+\b)", log or ""):
        match = re.match(
            r"\s*тест(\d+)\s+\{ОбщийМодуль\.КодКандидата\.Модуль\((\d+)\)\}:\s*([^;\n]+)", part
        )
        if match:
            test, line, message = match.groups()
            grouped[(int(line), message.strip())].append(int(test))
    return [{"line": n, "message": msg, "tests": tests} for (n, msg), tests in grouped.items()]


def outcome_of(answer, evaluation):
    scores = _pick(evaluation["scores"], "SMOPQ")
    d = evaluation["detail"]
    s, m, o, p = (d.get(k) or {} for k in "SMOP")
    outcome = answer.get("outcome") or "solution"
    if outcome == "solution":
        if scores.get("M") == 10:
            outcome = "solved"
        elif m.get("compile_errors") or s.get("engine_parsed") is False:
            outcome = "compile"
        elif m.get("platform_error_tests") or m.get("status") == "candidate_error":
            outcome = "runtime"
        else:
            outcome = "wrong"
    return outcome


def _attempt(answer, evaluation, min_o):
    outcome = outcome_of(answer, evaluation)
    scores = _pick(evaluation["scores"], "SMOPQ")
    d = evaluation["detail"]
    s, m, o, p = (d.get(k) or {} for k in "SMOP")
    trace = list(_trace(answer.get("context_trace") or []))
    loaded = answer.get("context_objects") or []
    calls = answer.get("api_requests") or []
    actual = bool(calls) and all(c.get("cost_usd") is not None for c in calls)
    costs = {}
    for stage, key in (("metadata", "context_cost"), ("code", "cost_total")):
        costs[key] = (
            round(math.fsum(c["cost_usd"] for c in calls if c.get("stage") == stage), 12)
            if actual
            else answer.get(key)
        )
    profiles = o.get("profiles") or ({"main": o} if o.get("sizes") else {})
    return {
        "index": answer["run_index"],
        "scores": scores,
        "accepted": accepted(evaluation, min_o=min_o),
        **_pick(answer, _USAGE),
        **costs,
        "cost_source": "api" if actual else "estimate",
        "rounds": sum(t["kind"] == "model" for t in trace),
        "calls": sum(t["kind"] == "tool" for t in trace),
        "objects": len(loaded),
        "duplicates": sum(bool(t.get("duplicate")) for t in trace),
        "detail": {
            "outcome": outcome,
            "code": extract_code(answer["response"]) if answer["outcome"] == "solution" else "",
            "meta": _pick(
                answer,
                (
                    "generated_at",
                    "max_tokens",
                    "temperature",
                    "reasoning_effort",
                    "tokens_reasoning",
                    "finish_reason",
                    "context_stop",
                ),
            ),
            "trace": trace,
            "loaded": loaded,
            "syntax": _pick(s, ("root_causes", "engine_parsed", "errors")),
            "tests": _pick(
                m,
                (
                    "passed",
                    "total",
                    "meaning_passed",
                    "meaning_total",
                    "compile_error_lines",
                    "compile_errors",
                    "unverified_tests",
                ),
            ),
            "errors": _errors(m.get("log")),
            "platform": _pick(p, ("clean", "judged", "platform_errors", "platform_error_tests")),
            "unmeasured": {
                k: d[k]["unmeasured"] for k in "SMOP" if (d.get(k) or {}).get("unmeasured")
            },
            "profiles": {
                k: _pick(v, ("score", "growth", "metric", "sizes", "counts"))
                for k, v in profiles.items()
            },
        },
    }


def open_details(experiment, result, models, opened, min_o):
    """Формируем только из проверенных пар. Сопоставление по индексам, не по позиции."""
    raw = {(p["model_id"], p["task_id"]): p for p in experiment["task_results"]}
    scored = {(p["model_id"], p["task_id"]): p for p in result["tasks"]}
    output = {}
    for mid, (key, n) in models.items():
        tasks = []
        for tid in sorted(opened):
            answers = {r["run_index"]: r for r in raw[mid, tid]["runs"]}
            evaluations = {r["run_index"]: r for r in scored[mid, tid]["runs"]}
            tasks.append(
                {"id": tid, "runs": [_attempt(answers[i], evaluations[i], min_o) for i in range(n)]}
            )
        content = json.dumps(
            tasks, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")
        ).encode()
        output[key] = (hashlib.sha256(content).hexdigest(), content)
    return output
