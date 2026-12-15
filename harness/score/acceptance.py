"""Функциональный успех и дополнительная приёмка платформенного решения."""


def solved(scores: dict) -> bool:
    return scores.get("M") == 10


def accepted(run: dict, *, min_o: int) -> bool:
    scores = run["scores"]
    if not solved(scores) or scores.get("P") != 10:
        return False
    if scores.get("O") is None:
        return (run["detail"].get("O") or {}).get("unmeasured") == "no_execution_profile"
    return scores["O"] >= min_o
