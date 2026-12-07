"""Счётчики одного ответа. Кеш входит во вход, рассуждения входят в выход."""

from dataclasses import dataclass


def _count(data: dict, *keys: str) -> int | None:
    for key in keys:
        value = data.get(key)
        if isinstance(value, str) and value.isdecimal():
            try:
                value = int(value)
            except ValueError:
                continue
        if type(value) is int and value >= 0:
            return value
    return None


def _details(data: dict, *keys: str) -> dict:
    for key in keys:
        value = data.get(key)
        if isinstance(value, dict) and value:
            return value
    return {}


@dataclass(frozen=True)
class TokenUsage:
    tokens_input: int | None
    tokens_output: int | None
    tokens_total: int | None
    tokens_cached: int | None
    tokens_cache_write: int | None
    tokens_reasoning: int | None

    @property
    def fresh(self) -> int | None:
        if self.tokens_input is None or self.tokens_cached is None:
            return None
        return self.tokens_input - self.tokens_cached

    def result_fields(self) -> dict[str, int]:
        """В журнале сохраняем неизвестные значения, в LLMResult исторически нужны числа."""
        return {key: value or 0 for key, value in vars(self).items()}


def parse_tokens(usage: object) -> TokenUsage:
    data = usage if isinstance(usage, dict) else {}
    inputs = _details(data, "prompt_tokens_details", "input_tokens_details")
    outputs = _details(
        data, "completion_tokens_details", "output_tokens_details", "completionTokensDetails"
    )
    prompt = _count(data, "prompt_tokens", "input_tokens", "inputTextTokens")
    output = _count(data, "completion_tokens", "output_tokens", "completionTokens")
    total = _count(data, "total_tokens", "totalTokens")
    if not total and (prompt is not None or output is not None):
        total = (prompt or 0) + (output or 0)
    cached = _count(inputs, "cached_tokens")
    if cached is None:
        cached = _count(data, "cached_tokens")
    if cached is not None and prompt is not None and cached > prompt:
        cached = None
    writes = _count(inputs, "cache_write_tokens")
    if writes is None:
        writes = _count(data, "cache_write_tokens")
    reasoning = _count(outputs, "reasoning_tokens", "reasoningTokens")
    return TokenUsage(prompt, output, total, cached, writes, reasoning)


def combined_tokens(current, previous) -> dict[str, int]:
    """Счётчики попытки включают повторы. Текст и статус остаются от последнего ответа."""
    return {
        name: getattr(current, name) + getattr(previous, name)
        for name in TokenUsage.__annotations__
    }
