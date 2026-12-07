from harness.generate.context.discovery import discovery_stats
from harness.generate.runner.results import RunResult


def test_repeated_calls_and_finish_are_disjoint():
    trace = []
    for i, tokens in enumerate([20, 30, 40], 1):
        trace.append(dict(kind="model", iteration=i, tokens_total=tokens))
        if i == 3:
            trace.append(dict(kind="tool", iteration=i, name="finish_research", arguments={}))
        else:
            for _ in range(2 if i == 1 else 1):
                trace.append(
                    dict(
                        kind="tool",
                        iteration=i,
                        name="search_objects",
                        arguments={"query": "abc"},
                        result="(ничего не найдено по «abc»)",
                    )
                )
    run = RunResult(run_index=0, context_trace=trace, context_stop="finish_research")
    d = run.model_dump()["discovery"]
    assert d["calls"] == 3 and d["duplicate_calls"] == 2
    assert d["repeat_only_rounds"] == 1 and d["repeat_only_tokens"] == 30
    assert d["finish_only_rounds"] == 1 and d["finish_only_tokens"] == 40
    assert d["empty_searches"] == 3 and d["blank_queries"] == 0
    assert d["limit_reached"] is False
    assert RunResult.model_validate_json(run.model_dump_json()).discovery == d


def test_partial_history_has_no_invented_measurements():
    assert discovery_stats([]) == {}
    trace = [
        dict(iteration=1, kind="tool", name="get_object_structure", arguments={"name": "A"}),
        dict(iteration=1, kind="tool", name="search_objects", arguments={"query": "a"}),
        dict(
            iteration=2,
            kind="tool",
            name="search_objects",
            arguments={"query": " "},
            result="(пустой запрос)",
        ),
    ]
    d = discovery_stats(trace)
    assert d["limit_reached"] is None and d["unique_objects"] is None
    assert d["blank_queries"] == 1 and d["search_results_known"] == 1
    assert d["empty_search_rate"] == 1 and d["results_known"] == 1
    assert discovery_stats(trace[:2])["empty_search_rate"] is None


def test_aliases_and_limits():
    trace = [
        dict(
            iteration=1,
            kind="tool",
            name="get_object_structure",
            arguments={"name": name},
            result="Справочник.A",
        )
        for name in ("A", "Справочник.A")
    ]
    for limit in ("object_limit", "round_limit", "character_limit"):
        d = discovery_stats(trace, limit)
        assert d["limit_reached"] and d["duplicate_calls"] == 0
        assert d["unique_objects"] == 1 and d["repeated_objects"] == 1
