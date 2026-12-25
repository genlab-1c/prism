"""Представление расхода по каналам и этапам генерации."""

from harness.generate.usage.pricing import rubles


def usage_lines(summary: dict, channel: str, rate: float) -> list[str]:
    label = {
        "openrouter": "OpenRouter",
        "aitunnel": "AI Tunnel",
        "gigachat": "GigaChat",
        "yandexgpt": "YandexGPT",
        "yandex_responses": "Yandex Responses",
        "openai_compat": "OpenAI Compatible",
    }.get(channel, channel)
    lines = [f"  {label} · сохранённые запросы с повторами"]
    for stage, stats in summary.items():
        name = "Поиск" if stage == "metadata" else "Код"
        n = stats["requests"]
        ratio = stats.get("cache_read_ratio")
        cost = stats.get("known_cost_usd")
        prices = []
        if cost is not None:
            prices.append(f"≈ {rubles(cost, rate)} ({stats['cost_known']}/{n})")
        if stats.get("known_cost_rub") is not None:
            prices.append(f"{stats['known_cost_rub']:.6f} ₽ ({stats['rub_known']}/{n})")
        price = " · ".join(prices) or f"— (0/{n})"
        share = f"{ratio:.1%}" if ratio is not None else "—"
        lines.append(f"  {name} · кэш {share} ({stats.get('cache_known', 0)}/{n}) · цена {price}")
        lines.append(
            f"    Вход · новые {stats['tokens_fresh'] if stats.get('cache_known', 0) else '—'}"
            f" · из кэша {stats['tokens_cached'] if stats.get('cache_known', 0) else '—'}"
            f" · запись {stats['tokens_cache_write'] if stats.get('write_known', 0) else '—'}"
            f" ({stats.get('write_known', 0)}/{n})"
        )
    return lines
