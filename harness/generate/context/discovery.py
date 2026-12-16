"""Диагностика записанных действий. Не влияет на выбор инструментов и оценку."""

from __future__ import annotations

import json


def discovery_stats(trace: list[dict], stop: str = "") -> dict:
    if not trace:
        return {}

    seen = set()
    objects = set()
    rounds = {}
    calls = duplicates = results = searches = known_searches = misses = 0
    blank_queries = structures = known_structures = repeated_objects = 0
    repeat_rounds = repeat_tokens = finish_rounds = finish_tokens = 0
    for event in trace:
        iteration = event.get("iteration")
        if event.get("kind") == "model":
            rounds[iteration] = (event.get("tokens_total", 0), [])
        elif event.get("kind") == "tool":
            rounds.setdefault(iteration, (0, []))[1].append(event)

    for tokens, tools in rounds.values():
        if len(tools) == 1 and tools[0]["name"] == "finish_research":
            finish_rounds += 1
            finish_tokens += tokens
            continue
        # Повтор внутри одного пакета учитывается в вызовах. Весь раунд повторный,
        # только если каждый его запрос уже встречался в предыдущих раундах.
        only_repeats = bool(tools)
        for tool in tools:
            name = tool["name"]
            if name == "finish_research":
                only_repeats = False
                continue
            args = tool.get("arguments") or {}
            key = (name, json.dumps(args, sort_keys=True))
            calls += 1
            repeated = key in seen or bool(tool.get("duplicate") and tool.get("repeat_of"))
            duplicates += repeated
            only_repeats &= repeated
            seen.add(key)
            result = tool.get("result")
            known = isinstance(result, str)
            results += known
            if name == "search_objects":
                searches += 1
                blank_queries += not str(args.get("query") or "").strip()
                if known:
                    known_searches += 1
                    misses += result.startswith(("(ничего не найдено", "(пустой запрос)"))
            elif name == "get_object_structures":
                for item in tool.get("items", []):
                    if item.get("skipped"):
                        continue
                    structures += 1
                    known_structures += 1
                    if item.get("duplicate"):
                        repeated_objects += 1
                    elif item.get("object"):
                        objects.add(item["object"])
            elif name == "get_object_structure":
                structures += 1
                if known:
                    known_structures += 1
                    if result and "не найден" not in result:
                        # Полное и короткое имена могут вернуть одну структуру.
                        repeated_objects += result in objects
                        objects.add(result)
        if only_repeats:
            repeat_rounds += 1
            repeat_tokens += tokens

    return dict(
        rounds=len(rounds),
        calls=calls,
        results_known=results,
        duplicate_calls=duplicates,
        duplicate_rate=duplicates / calls if calls else None,
        searches=searches,
        blank_queries=blank_queries,
        search_results_known=known_searches,
        empty_searches=misses if known_searches else None,
        empty_search_rate=misses / known_searches if known_searches else None,
        structures=structures,
        structure_results_known=known_structures,
        unique_objects=len(objects) if known_structures == structures else None,
        repeated_objects=repeated_objects if known_structures == structures else None,
        limit_reached=stop in {"object_limit", "round_limit", "character_limit"} if stop else None,
        repeat_only_rounds=repeat_rounds,
        repeat_only_tokens=repeat_tokens,
        finish_only_rounds=finish_rounds,
        finish_only_tokens=finish_tokens,
    )
