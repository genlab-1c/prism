"""Тесты S-скорера (harness/score/syntax.py).

Два среза:
1. Без BSL LS: банды из протокола (число причин → балл), парность, кластеризация
   каскада ParseError, исключение стиля — на синтетических диагностиках.
2. Интеграция с BSL LS (skipif при отсутствии jar/java): чистый код → 10,
   сломанная парность → 0.
"""

from __future__ import annotations

import pytest

from harness.execute import bsl_ls
from harness.score import syntax
from harness.score.metrics import load_protocol_l1


@pytest.fixture(scope="module")
def proto():
    return load_protocol_l1()


BALANCED = "Функция Ф()\nКонецФункции"  # парный текст для проверок не про парность


def diag(code: str, line: int, severity: str = "error") -> dict:
    return {"code": code, "severity": severity, "message": "", "line": line}


# ── банды из протокола (число причин → балл) ─────────────────────────────────


@pytest.mark.parametrize(
    "n,expected",
    [
        (0, 10),
        (1, 8),
        (2, 6),
        (3, 6),
        (4, 4),
        (6, 4),
        (7, 2),
        (99, 2),
    ],
)
def test_band_from_protocol(proto, n, expected):
    assert proto.scoring("S").score_for(n) == expected


# ── score_s на синтетических диагностиках ────────────────────────────────────


def test_clean_code_full_score(proto):
    s, det = syntax.score_s([], proto, BALANCED)
    assert s == 10 and det["root_causes"] == 0 and det["balanced"]


def test_single_parse_error(proto):
    s, det = syntax.score_s([diag("ParseError", 2)], proto, BALANCED)
    assert s == 8 and det["parse_error_clusters"] == 1


def test_parse_errors_cluster_as_one(proto):
    """Две ошибки в пределах cluster_gap строк — одна корневая причина."""
    s, det = syntax.score_s([diag("ParseError", 2), diag("ParseError", 4)], proto, BALANCED)
    assert det["parse_error_clusters"] == 1 and s == 8


def test_parse_errors_separate_clusters(proto):
    s, det = syntax.score_s([diag("ParseError", 2), diag("ParseError", 10)], proto, BALANCED)
    assert det["parse_error_clusters"] == 2 and s == 6


def test_compile_blocker_counts(proto):
    """compile-блокер (не ParseError) тоже корневая причина."""
    s, det = syntax.score_s([diag("ProcedureReturnsValue", 3)], proto, BALANCED)
    assert det["blockers"] == 1 and s == 8


def test_style_diagnostics_excluded(proto):
    """Стиль/стандарты не входят в S (уходят в O)."""
    s, _ = syntax.score_s([diag("OneStatementPerLine", 2, "information")], proto, BALANCED)
    assert s == 10


def test_parity_broken_is_zero(proto):
    """Функция без КонецФункции → структура разрушена → 0 минуя пороги."""
    s, det = syntax.score_s([], proto, "Функция Ф()\n    Возврат 1;")
    assert s == 0 and not det["balanced"]


def test_parity_ignores_keywords_in_strings(proto):
    """Ключевые слова внутри литералов не ломают парность."""
    s, det = syntax.score_s(
        [], proto, 'Функция Ф()\n    Текст = "КонецФункции Цикл";\nКонецФункции'
    )
    assert det["balanced"] and s == 10


# ── выбор режима инструмента (без docker) ────────────────────────────────────


def test_get_analyzer_docker_by_default(monkeypatch):
    monkeypatch.delenv("PRISM_BSL", raising=False)
    analyzer = bsl_ls.get_analyzer()
    assert analyzer.name == "docker" and "prism-bsl-ls" in analyzer.image


def test_get_analyzer_local_by_env(monkeypatch):
    monkeypatch.setenv("PRISM_BSL", "local")
    assert bsl_ls.get_analyzer().name == "local"


def test_get_analyzer_unknown_mode_rejected():
    with pytest.raises(ValueError):
        bsl_ls.get_analyzer("nope")


# ── интеграция: BSL LS ───────────────────────────────────────────────────────

requires_bsl = pytest.mark.skipif(
    not bsl_ls.available(), reason="BSL LS не установлен (./tools/get-bsl-ls.sh) или нет java 21+"
)


@requires_bsl
@pytest.mark.slow
def test_integration_clean_and_broken(proto, tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "good.bsl").write_text(
        "Функция Ф(А) Экспорт\n    Возврат А;\nКонецФункции\n", encoding="utf-8"
    )
    (src / "bad.bsl").write_text(
        "Функция Г(А) Экспорт\n    Для И = 0 По 5 Цикл\n        Возврат\n", encoding="utf-8"
    )
    diags = bsl_ls.analyze(src, tmp_path / "out")
    s_good, _ = syntax.score_s(
        diags.get("good.bsl", []), proto, (src / "good.bsl").read_text(encoding="utf-8")
    )
    s_bad, det_bad = syntax.score_s(
        diags.get("bad.bsl", []), proto, (src / "bad.bsl").read_text(encoding="utf-8")
    )
    assert s_good == 10
    assert s_bad == 0 and not det_bad["balanced"]  # обрезанная генерация


# ── английские ключевые слова BSL ────────────────────────────────────────────


def test_parity_counts_english_keywords(proto):
    """BSL принимает английские ключевые слова, и модели мешают их с русскими.

    Видя только русские, проверка парности звала сбалансированным код с незакрытым
    `for each … do`: открывашку она не замечала вовсе.
    """
    broken = "Функция Ф()\n for each э in м do\n  если истина тогда\n КонецФункции"
    score, detail = syntax.score_s([], proto, module_text=broken)
    assert score == 0 and detail["balanced"] is False


def test_parity_accepts_mixed_language_blocks(proto):
    """Русская открывашка с английским закрытием — код парный, S не обнулять."""
    mixed = "Function Ф()\n Если Истина Тогда\n  Возврат 1;\n EndIf;\nКонецФункции"
    score, detail = syntax.score_s([], proto, module_text=mixed)
    assert detail["balanced"] is True and score == 10


# ── вердикт движка исполнения (compile_check протокола) ─────────────────────


def test_engine_failure_forces_at_least_one_cause(proto):
    """Движок не собрал модуль — значит причина есть, даже если парсер её не увидел.

    Ровно эта дыра и была: BSL LS ставил «компилируется без ошибок» коду, который
    OneScript не разбирает. Точного числа причин движок не даёт, поэтому минимум один.
    """
    out = "{Модуль /sandbox/cand.check.os / Error in line 4,1 / Expecting symbol: Do}"
    score, detail = syntax.score_s(
        [], proto, module_text="Функция Ф() КонецФункции", compile_output=out
    )
    assert detail["root_causes"] == 1
    assert detail["engine_parsed"] is False and "Expecting symbol" in detail["engine_error"]
    # Одна причина по таблице стоит 8, но модуль НЕ собрался, а баллы выше потолка
    # утверждают обратное — отсюда срезка до compile_check.ceiling (см. следующий тест).
    assert score == syntax.syntax_ceiling(proto) == 6


def test_broken_module_cannot_score_above_the_ceiling(proto):
    """Восьмёрка и десятка означают «собирается». Не собрался — выше потолка не поднимаемся.

    Без потолка несобравшийся модуль с одной причиной давал S=8, и эта восьмёрка тянула
    вверх Q: запись (S=8, M=0, остальное не измерено) получала Q=4.0 против 3.33 у модуля,
    который собрался, дошёл до базы и наврал в метаданных. Перекос был не виден, пока ось P
    ставила ноль всему, что до базы не дошло; снятие того нуля его обнажило.
    """
    broken = "{Модуль / Error in line 4,1 / Expecting symbol: Do}"
    for causes in (0, 1):
        diags = [{"code": "ParseError", "line": 10}] * causes
        score, _ = syntax.score_s(
            diags, proto, module_text="Функция Ф() КонецФункции", compile_output=broken
        )
        assert score <= syntax.syntax_ceiling(proto)
    # Потолок живёт в протоколе, а не в коде: нет ключа — нет и срезки.
    bare = proto.model_copy(deep=True)
    bare.axes["S"].compile_check = {}
    assert syntax.syntax_ceiling(bare) == 10


def test_engine_clean_keeps_parser_verdict(proto):
    """Движок собрал — балл остаётся тем, что насчитал парсер."""
    score, detail = syntax.score_s(
        [], proto, module_text="Функция Ф() КонецФункции", compile_output="No errors."
    )
    assert score == 10 and detail["root_causes"] == 0 and detail["engine_parsed"] is True


def test_unresolved_name_is_not_a_syntax_error(proto):
    """`Symbol not found` — не синтаксис: по конституции несуществующие имена вне оси S.

    Иначе балл зависел бы от того, насколько словарь OneScript совпадает с платформой 1С.
    """
    out = "{Модуль / Error in line 2,9 / Symbol not found ДобавитьКДате}"
    score, detail = syntax.score_s(
        [], proto, module_text="Функция Ф() КонецФункции", compile_output=out
    )
    assert score == 10 and detail["engine_parsed"] is True


def test_parity_still_wins_over_engine(proto):
    """Разрушенная структура — по-прежнему ноль, даже если движок промолчал.

    Без этого обрезанная генерация поднялась бы с 0 до 8 (проверено на корпусе: 18 записей).
    """
    truncated = "Функция Ф()\n Если Истина Тогда\n  Возврат 1;\n"
    score, detail = syntax.score_s([], proto, module_text=truncated, compile_output="No errors.")
    assert score == 0 and detail["balanced"] is False


def test_no_engine_verdict_changes_nothing(proto):
    """Раннер недоступен — вердикта нет, считает только парсер (как было раньше)."""
    score, detail = syntax.score_s([], proto, module_text="Функция Ф() КонецФункции")
    assert score == 10 and "engine_parsed" not in detail


def test_zero_gap_keeps_adjacent_errors_separate(proto):
    variant = proto.model_copy(deep=True)
    variant.axes["S"].cluster_gap = 0
    errors = [diag("ParseError", 1), diag("ParseError", 2)]
    assert syntax.score_s(errors, proto)[1]["root_causes"] == 1
    assert syntax.score_s(errors, variant)[1]["root_causes"] == 2
