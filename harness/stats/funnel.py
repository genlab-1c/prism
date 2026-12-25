"""Воронка отказа: где и как умирает прогон, а не сколько он набрал баллов.

Лидерборд баллов отвечает «насколько хорошо». Воронка отвечает на другое:
 • ГДЕ модель ломается — на каком этапе конвейера (разбор → запуск → верно);
 • КАК ломается — типизированная причина (см. metrics/error_taxonomy.yaml).

Три общих ворота (обе категории заполняют все три; токенчейн разный, но смысл один):
 1. разбор  — модуль прошёл статический разбор/компиляцию инструмента
              (кат. A: BSL Language Server; кат. B: 1С /CheckModules).
 2. запуск  — дошёл до выполнения тестов: нашлась точка входа, нет падения в исполнении.
 3. верно   — все скрытые тесты пройдены.

Ключевой принцип честности — АТРИБУЦИЯ К КОРНЮ, без двойного счёта. Один корень даёт
каскад: не скомпилировался → автоматически 0 по M/P/O. Поэтому причина засчитывается
ТАМ, ГДЕ ПРОГОН ВПЕРВЫЕ УМЕР, а не на каждой оси отдельно. Колонка воронки — это
кумулятивная доля доживших до этапа, а не независимые проценты.

Вход — структура auto_l1 (как пишет orchestrate) + словарь ошибок (harness.score.metrics).
"""

from __future__ import annotations

import re
from collections import Counter

from harness.score.acceptance import solved as is_solved

STAGES = ("разбор", "запуск", "верно")

# Чем закончилась попытка — человеческое слово вместо «дожил до этапа N». Делим по
# ПРИРОДЕ провала, не по этапу: «ошибка выполнения» собирает все падения (не запустилось,
# исключение, обращение к несуществующим объектам базы), «неверный ответ» — когда код
# отработал, но результат не тот. Сумма по группам = все измеренные прогоны (100%).
# Порядок — от лучшего к худшему.
BUCKETS = (
    "решено",
    "неверный ответ",
    "ошибка выполнения",
    "не компилируется",
    "не измерено",  # сбой окружения: вина НЕ модели, но и молчать о нём нельзя
)

# Этап-псевдоним для прогонов, которые не дожили до первых ворот по вине окружения.
# Раньше такие записи просто выпадали из воронки (возврат None), и доли считались от
# меньшего знаменателя: инфраструктурный сбой становился невидимым. Хуже того, таймаут
# кат. A классифицировался как M.RUNTIME «сбой при выполнении», то есть выглядел дефектом
# модели. Теперь это отдельная корзина с вину-меткой infra.
INFRA_STAGE = "окружение"


def bucket_of(outcome: dict) -> str:
    """Чем кончилась попытка: решено / неверный ответ / ошибка выполнения / не компилируется."""
    died = outcome["died"]
    if died is None:
        return "решено"
    if died == INFRA_STAGE:
        return "не измерено"
    if died == "разбор":
        return "не компилируется"
    if died == "запуск":
        return "ошибка выполнения"
    # died == "верно": код отработал, но тесты не прошли — результат не тот ИЛИ упало
    return "неверный ответ" if outcome["code"] == "M.WRONG" else "ошибка выполнения"


def _category(task_id: str, meaning: dict) -> str:
    """Категория по контракту результата; префикс ID есть лишь у старого банка.

    Выпуски используют ID вида P1-1-017, поэтому для них выбираем ворота по форме
    исполнения: 1С даёт status, OneScript — executed.
    """
    prefix = (task_id or "?")[:1].upper()
    if prefix in {"A", "B"}:
        return prefix
    if "status" in meaning:
        return "B"
    if "executed" in meaning:
        return "A"
    return "?"


def _classify(text: str, taxonomy: dict) -> tuple[str, str, str] | None:
    """Первое правило словаря, чей фрагмент встретился в тексте → (код, имя, вина)."""
    if not text:
        return None
    for rule in taxonomy.get("rules", []):
        if any(frag in text for frag in rule.get("match", [])):
            return rule["code"], rule["label"], rule.get("blame", "model")
    return None


def _default(taxonomy: dict, key: str) -> tuple[str, str, str]:
    d = taxonomy["defaults"][key]
    return d["code"], d["label"], d.get("blame", "model")


_METHOD_RE = re.compile(r"(?:Method not found|Метод объекта не обнаружен)\s*\(([^)]+)\)")


def _refine_nomethod(text: str, taxonomy: dict, hit: tuple[str, str, str]) -> tuple[str, str, str]:
    """Уточнить «вызов несуществующего метода»: метода нет или он не у того типа?

    В трёх четвертях случаев корпуса (414 из 522) метод в платформе ЕСТЬ, просто у другого
    объекта: `Массив.Сортировать` при том, что `Сортировать` живёт у `ТаблицаЗначений`.
    Подпись «метода не существует» там неверна и сбивает читателя. Имя вне словаря
    (metrics/error_taxonomy.yaml) классифицируется как раньше — молчаливой подмены нет.
    """
    if hit[0] != "M.NOMETHOD":
        return hit
    m = _METHOD_RE.search(text)
    if not m:
        return hit
    name = m.group(1).strip()
    owner = (taxonomy.get("method_owners") or {}).get(name)
    if owner:
        return "M.WRONG_TYPE", f"метод «{name}» вызван не у того типа (он у {owner})", "model"
    if name in set(taxonomy.get("platform_unknown_methods") or []):
        return "M.NOMETHOD", f"метода «{name}» в платформе нет", "model"
    return hit


def _infra_outcome(run: dict, taxonomy: dict) -> dict | None:
    """Прогон сорвался по вине окружения, а не кода → отдельный исход, а не молчание.

    Три источника: генерация не состоялась (сеть/доступ), кат. B отдала infra_error или
    no_result, кат. A упёрлась в СТОРОЖА ПО ЧАСАМ. Последнее важно не спутать с исчерпанием
    бюджета процессорного времени: бюджет жжёт сам кандидат, это его вина (см. протокол 1.4.0).
    """
    det = run.get("detail") or {}
    m, s = det.get("M") or {}, det.get("S") or {}
    reasons = " ".join(
        str(x.get("reason") or "") for x in (m, s, det.get("P") or {}, det.get("O") or {})
    )
    if (
        m.get("lock_check_required")
        and m.get("lock_before_read") is None
        and m.get("passed")
        and run.get("scores", {}).get("M") is None
    ):
        key = "no_result"
    elif "генерация не удалась" in reasons:
        key = "generation"
    elif m.get("status") in ("infra_error", "no_result") or "исполнение не состоялось" in reasons:
        key = "no_result"
    elif m.get("timed_out") and not m.get("cpu_exhausted"):
        key = "timeout"
    else:
        return None
    code, label, blame = _default(taxonomy, key)
    detail_text = (m.get("infra_detail") or "")[:200]
    return {
        "reached": 0,
        "died": INFRA_STAGE,
        "code": code,
        "label": label,
        "blame": blame,
        "infra_detail": detail_text,
    }


def run_outcome(run: dict, taxonomy: dict) -> dict | None:
    """Судьба одного прогона: до какого этапа дожил и (если умер) почему.

    Возврат: {"reached": int 0..3 — пройдено ворот, "died": stage|None,
              "code": str|None, "label": str|None, "blame": model|task|harness|infra}.
    Сбой окружения больше НЕ выпадает молча: он получает этап INFRA_STAGE и вину infra
    (раньше возвращался None, и доли считались от меньшего знаменателя).
    """
    det = run.get("detail") or {}
    s = det.get("S") or {}
    m = det.get("M") or {}
    cat = _category(run.get("task_id", ""), m)
    scores = run.get("scores") or {}

    infra = _infra_outcome(run, taxonomy)
    if infra is not None:
        return infra
    if scores.get("S") is None and not s:
        # оси S нет и причина неизвестна — всё равно не прячем, иначе знаменатель врёт
        code, label, blame = _default(taxonomy, "no_result")
        return {"reached": 0, "died": INFRA_STAGE, "code": code, "label": label, "blame": blame}

    # ── ворота 1: разбор / компиляция ────────────────────────────────────────
    if cat == "B":
        # в 1С /CheckModules разбор и компиляция слиты: candidate_error ⟺ не собрался
        compiled = m.get("status") != "candidate_error"
        compile_text = "; ".join(m.get("compile_errors") or []) or m.get("log") or ""
    else:
        # кат. A: статический разбор BSL LS (root_causes) отдельно от OneScript
        compiled = s.get("root_causes", 0) == 0
        compile_text = "; ".join(s.get("errors") or [])
    if not compiled:
        code, label, blame = _classify(compile_text, taxonomy) or _default(taxonomy, "parse")
        return {"reached": 0, "died": "разбор", "code": code, "label": label, "blame": blame}

    # ── ворота 2: запуск (точка входа найдена, исполнение без падения) ────────
    if cat == "B":
        ran = m.get("status") == "ok"  # ok = собралось и тесты выполнились
        run_text = m.get("log") or ""
    else:
        ran = bool(m.get("executed")) and m.get("entry_point") is not None
        run_text = "; ".join(m.get("errors") or [])
    if not ran:
        no_entry = (cat == "B" and m.get("status") == "no_entry") or (
            cat == "A" and m.get("entry_point") is None
        )
        if no_entry:
            code, label, blame = _default(taxonomy, "noentry")
        else:
            code, label, blame = _refine_nomethod(
                run_text, taxonomy, _classify(run_text, taxonomy) or _default(taxonomy, "run")
            )
        return {"reached": 1, "died": "запуск", "code": code, "label": label, "blame": blame}

    # ── ворота 3: верно (все тесты пройдены) ─────────────────────────────────
    # M включает дополнительные проверки, например порядок блокировки.
    # В старых отчётах встречаются только счётчики самих тестов.
    total = m.get("meaning_total", m.get("total")) or 0
    passed = m.get("meaning_passed", m.get("passed")) or 0
    solved = is_solved(scores) if "M" in scores else total > 0 and passed == total
    if not solved:
        # Платформенная причина (кат. B) — только если тест упал ИМЕННО на метаданных.
        # Сырого `platform_errors` мало: список маркеров включает общий «(Выполнить)», под
        # которым лежит и кривой текст запроса. Без этой проверки воронка вешала бы вину на
        # ось P там, где скорер P считает тест чистым или непроверенным — два разных ответа
        # про одну запись. Граница осей должна быть одна на весь харнесс.
        if m.get("platform_error_tests"):
            code, label, blame = _default(taxonomy, "meta")
        else:
            text = m.get("log") or "; ".join(m.get("errors") or [])
            hit = _classify(text, taxonomy)
            # нет исключения в тексте → код отработал и тихо дал неверный ответ
            code, label, blame = _refine_nomethod(
                text, taxonomy, hit or _default(taxonomy, "wrong")
            )
        return {"reached": 2, "died": "верно", "code": code, "label": label, "blame": blame}

    return {"reached": 3, "died": None, "code": None, "label": None, "blame": None}


def model_funnel(runs: list[dict], taxonomy: dict) -> dict | None:
    """Воронка одной модели по всем её прогонам.

    Возврат:
      "n"       — измеренных прогонов;
      "buckets" — {исход: число прогонов} в порядке BUCKETS (сумма = n) — это и есть отсев;
      "solved"  — доля «решено» (0..1), ключ сортировки;
      "cause"   — (человеч. причина, число) самой частой поломки среди НЕ решённых.
    reach (кумулятивная доля доживших) оставлен для тех, кому нужна классическая воронка.
    """
    outcomes = [o for o in (run_outcome(r, taxonomy) for r in runs) if o is not None]
    n = len(outcomes)
    if not n:
        return None
    buckets = {b: 0 for b in BUCKETS}
    for o in outcomes:
        buckets[bucket_of(o)] += 1
    reach = {STAGES[i]: sum(o["reached"] > i for o in outcomes) / n for i in range(3)}
    causes = Counter(o["label"] for o in outcomes if o["died"] is not None)
    top = causes.most_common(1)
    cause = (top[0][0], top[0][1]) if top else None
    return {
        "n": n,
        "buckets": buckets,
        "solved": buckets["решено"] / n,
        "reach": reach,
        "cause": cause,
    }


def funnel(result: dict, taxonomy: dict) -> list[tuple[str, dict]]:
    """Воронки всех моделей результата, ранжир по доле дошедших до «верно» (убыв.).

    result — структура auto_l1; группы {model_id, model_name, runs} как в orchestrate.
    Прогоны помечаются task_id, чтобы run_outcome выбрал ворота по категории.

    Группировка — по ИМЕНИ модели, а не по (id, имя): у одной модели в результате может
    быть несколько id, если между прогонами сменился канал доступа (deepseek/deepseek-v4-flash
    на OpenRouter → deepseek-v4-flash на AITUNNEL). Ключ с id разрезал такую модель на две
    воронки, и в витрину уходила та, что осталась после dict(...) — доля решённых считалась
    по части задач. Ранжир по осям (_ranked) всегда группировал по имени; воронка обязана так же.
    """
    by_model: dict[str, list] = {}
    for t in result.get("tasks", []):
        for r in t["runs"]:
            by_model.setdefault(t["model_name"], []).append({**r, "task_id": t["task_id"]})

    rows: list[tuple[str, dict]] = []
    for mname, runs in by_model.items():
        f = model_funnel(runs, taxonomy)
        if f is not None:
            rows.append((mname, f))
    rows.sort(key=lambda kv: kv[1]["solved"], reverse=True)
    return rows
