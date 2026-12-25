"""Диагностика точных повторов в сохранённых ответах. Не участвует в генерации и SMOP."""

from itertools import groupby


def _first_repeat(text: str):
    """Первая позиция обнаружения (с единицы), правило и длина фрагмента."""
    if len(text) < 39:  # 20 непустых однобуквенных строк с разделителями
        return None
    line_hit = None
    position = 0
    for line, group in groupby(text.splitlines(keepends=True), key=lambda s: s.rstrip("\r\n")):
        for count, raw in enumerate(group, 1):
            position += len(raw)
            if count == 20 and line.strip():
                line_hit = (position, "lines", len(line))
                break
        if line_hit:
            break

    # Для периода p достаточно 1024-p совпадений со сдвигом p.
    end = line_hit[0] if line_hit else len(text)
    if end >= 1024:
        matches = [0] * 17
        for i in range(1, end):
            for period in range(1, min(i, 16) + 1):
                if text[i] == text[i - period]:
                    matches[period] += 1
                    if matches[period] + period >= 1024:
                        return i + 1, "fragment", period
                else:
                    matches[period] = 0
    return line_hit


def repetition_signals(run):
    signals = []
    for field in ("reasoning", "response"):
        if hit := _first_repeat(run.get(field) or ""):
            position, rule, period = hit
            signals.append(dict(field=field, position=position, rule=rule, period=period))
    return signals


def repeated_reasoning(run):
    """Сигнал длинного цикла. Не влияет на исход попытки и не хранит текст."""
    import re
    from collections import deque

    text = run.get("reasoning")
    if not isinstance(text, str) or len(text) < 1024:
        return None
    window = deque(maxlen=30)
    seen = set()
    count = 0
    for word in re.finditer(r"\w+", text.casefold()):
        window.append(word[0])
        if len(window) == 30:
            seen.add(hash(tuple(window)))
            count += 1
    if count < 500 or len(seen) * 2 >= count:
        return None
    return round(1 - len(seen) / count, 4)
