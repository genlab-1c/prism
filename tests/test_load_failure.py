from types import SimpleNamespace

import pytest

from harness.evaluation import load_failure as lf
from harness.score.acceptance import accepted


@pytest.fixture
def case(monkeypatch, tmp_path):
    spec = {
        "sizes": [16],
        "grow": {},
        "call": (
            'Итог = КодКандидата.{{ENTRY}}();\nЕсли Итог <> 5 Тогда ВызватьИсключение "Итог"; КонецЕсли'
        ),
    }
    profile = SimpleNamespace(model_dump=lambda: spec)
    task = SimpleNamespace(
        category="B",
        evaluation=True,
        canonical=True,
        perf=profile,
        optimization_applicable=True,
        dir=tmp_path,
        additional_profiles=lambda: {"rows": (profile, None)},
    )
    monkeypatch.setattr(lf, "load_conditions", lambda _: SimpleNamespace(environment=None))
    monkeypatch.setattr(lf, "read_yaml", lambda _: {})
    monkeypatch.setattr(lf, "scale_fixtures", lambda *_: {})
    monkeypatch.setattr(lf, "generate_fixtures_module", lambda _: "Фикстуры")
    monkeypatch.setattr(lf, "_control_passed", lambda *_: True)
    failed = {
        "unmeasured": "execution_failed",
        "fail_size": 16,
        "score": None,
        "note": "замер не состоялся на размере базы 16: КЛИЕНТ_ИСКЛЮЧЕНИЕ: {ОбщийМодуль.Тесты.Модуль(5)}: Итог",
    }
    o = {
        "profiles": {"main": failed, "rows": {"score": 8}},
        "required_profiles": ["main", "rows"],
        "unmeasured": "incomplete_profiles",
    }
    run = {"scores": {"S": 10, "M": 10, "P": 10, "O": None, "Q": 10}, "detail": {"O": o}}
    return run, task, "bank", "sha256:" + "a" * 64, 5


def test_confirmed_assertion_keeps_q_but_is_not_accepted(case, monkeypatch):
    assert lf.confirmed_load_failure(*case)
    assert case[0]["scores"]["Q"] == 10
    assert not accepted(case[0], min_o=6)
    monkeypatch.setattr(lf, "_control_passed", lambda *_: False)
    assert not lf.confirmed_load_failure(*case)


@pytest.mark.parametrize("reason", ["timeout", "no_result", "techlog_missing", "execution_failed"])
def test_other_missing_sample_blocks_publication(case, reason):
    case[0]["detail"]["O"]["profiles"]["rows"] = {"unmeasured": reason}
    assert not lf.confirmed_load_failure(*case)


def test_wrong_line_or_message_or_size_blocks_publication(case):
    main = case[0]["detail"]["O"]["profiles"]["main"]
    original = main["note"]
    for token in ("Итог", "(5)", "Тесты", "16"):
        main["note"] = original.replace(token, "другое")
        assert not lf.confirmed_load_failure(*case)
    main["note"] = original
    main["fail_size"] = 32
    assert not lf.confirmed_load_failure(*case)
