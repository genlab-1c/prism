"""Тесты оркестратора L1 (harness/evaluation/orchestrate.py).

Без OneScript: проверяется СВЯЗКА оркестратора, не сами скореры (их интеграция —
в test_meaning.py). Скорер M подменяется фейком, чтобы детерминированно проверить
гейтинг осей (N/A для категории, нереализованные, не запрошенные изданием) и
агрегацию Q поверх измеренного.
"""

from __future__ import annotations

import pytest

from harness.bank.tasks import Task, TaskEvaluation
from harness.evaluation import orchestrate
from harness.score.metrics import load_constitution, load_protocol_l1


@pytest.fixture(scope="module")
def const():
    return load_constitution()


@pytest.fixture(scope="module")
def proto():
    return load_protocol_l1()


def make_task(tmp_path, category="A", tests=None) -> Task:
    return Task(
        id="A1",
        name="проба",
        category=category,
        difficulty="easy",
        entry_point="Ф",
        signature="Ф()",
        prompt="…",
        dir=tmp_path,
        tests=tests,
    )


ALL_AXES = {"S", "M", "O", "P"}
NO_INSTRUMENTS = orchestrate.Instruments(runner=None, diagnostics=None)


# ── извлечение кода из ответа модели ─────────────────────────────────────────


def test_extract_fenced_1c():
    assert (
        orchestrate.extract_code("```1c\nФункция Ф()\nКонецФункции\n```")
        == "Функция Ф()\nКонецФункции"
    )


def test_extract_prose_around_fence():
    """Заборы среди текста: берём первый блок, обрамление отбрасываем."""
    resp = "Вот решение:\n```bsl\nКОД\n```\nГотово."
    assert orchestrate.extract_code(resp) == "КОД"


def test_extract_no_fence_returns_stripped():
    assert orchestrate.extract_code("  просто код  ") == "просто код"


# ── гейтинг осей и агрегация Q ───────────────────────────────────────────────


def test_non_testable_task_m_not_measured(const, proto, tmp_path):
    """Нет скрытых тестов → M=None (не ноль), Q=None (нечего усреднять)."""
    task = make_task(tmp_path, category="A", tests=None)
    scores, detail = orchestrate.score_candidate(
        task, "код", ALL_AXES, const, proto, tmp_path, NO_INSTRUMENTS
    )
    assert scores["M"] is None
    assert "нет скрытых тестов" in detail["M"]["reason"]
    assert scores["P"] is None  # P неприменима к A
    assert scores["S"] is None and detail["S"]["reason"]  # нет диагностик BSL LS → не измерена
    assert scores["Q"] is None


def test_q_aggregates_only_measured(const, proto, tmp_path, monkeypatch):
    """M подставлен фейком → Q = среднее по применимым измеренным (только M)."""
    monkeypatch.setitem(orchestrate.SCORERS, "M", lambda *a: (10, {"ok": True}))
    task = make_task(tmp_path, category="A")
    scores, _ = orchestrate.score_candidate(
        task, "x", ALL_AXES, const, proto, tmp_path, NO_INSTRUMENTS
    )
    assert scores["M"] == 10
    assert scores["S"] is None and scores["O"] is None  # пока не реализованы
    assert scores["P"] is None  # N/A для A
    assert scores["Q"] == 10.0


def test_fine_score_flows_to_continuous_q(const, proto, tmp_path, monkeypatch):
    """M плавный (8.0) проходит в scores как есть и даёт непрерывный Q — без округления."""
    monkeypatch.setitem(orchestrate.SCORERS, "M", lambda *a: (8.0, {"band": 6}))
    task = make_task(tmp_path, category="A")
    scores, detail = orchestrate.score_candidate(
        task, "x", ALL_AXES, const, proto, tmp_path, NO_INSTRUMENTS
    )
    assert scores["M"] == 8.0  # плавная оценка, не ступенька
    assert detail["M"]["band"] == 6  # ступенька сохранена для сверки с L2
    assert scores["Q"] == 8.0  # Q по единственной измеренной оси M


def test_unrequested_axis_skipped(const, proto, tmp_path, monkeypatch):
    """Издание не просит M → ось не считается, даже если скорер есть."""
    monkeypatch.setitem(orchestrate.SCORERS, "M", lambda *a: (10, {}))
    task = make_task(tmp_path, category="A")
    scores, _ = orchestrate.score_candidate(
        task, "x", {"S", "O", "P"}, const, proto, tmp_path, NO_INSTRUMENTS
    )
    assert scores["M"] is None
    assert scores["Q"] is None


# ── провал генерации (success=False) → N/A, а не 0 ───────────────────────────


def test_failed_generation_is_na_not_zero(const, tmp_path):
    """Упавший вызов (напр. 404) не должен скориться как «модель выдала плохой код»."""
    r = {"success": False, "error": "HTTP 404: unknown model", "run_index": 0}
    na = orchestrate._failed_generation_run(r, make_task(tmp_path), const)
    assert na is not None
    assert all(na["scores"][a] is None for a in const.axes)  # все оси «не измерено»
    assert na["scores"]["Q"] is None
    assert na["detail"]["coverage"] == {"measured": 0, "applicable": 3}
    assert "404" in na["detail"]["M"]["reason"]


@pytest.mark.parametrize("with_o, total", [(True, 4), (False, 3)])
def test_coverage_independent_of_requested_axes_and_generation(
    tmp_path, const, proto, monkeypatch, with_o, total
):
    task = make_task(tmp_path, category="B")
    task.evaluation = TaskEvaluation(optimization_applicable=with_o)
    for axis in "SMP":
        monkeypatch.setitem(orchestrate.SCORERS, axis, lambda *_: (10, {}))
    scores, detail = orchestrate.score_candidate(
        task, "", set("SMP"), const, proto, tmp_path, NO_INSTRUMENTS
    )
    assert scores["Q"] == 10
    assert detail["coverage"] == {"measured": 3, "applicable": total}
    assert detail["O"]["unmeasured"] == ("not_requested" if with_o else "no_execution_profile")
    failed = orchestrate._failed_generation_run({"success": False}, task, const)
    assert failed["detail"]["coverage"] == {"measured": 0, "applicable": total}
    assert failed["detail"]["O"]["unmeasured"] == (
        "generation_failed" if with_o else "no_execution_profile"
    )


def test_successful_or_legacy_run_scored_normally(const, tmp_path):
    task = make_task(tmp_path)
    assert orchestrate._failed_generation_run({"success": True}, task, const) is None
    assert orchestrate._failed_generation_run({}, task, const) is None


# ── выбор свежих прогонов/оценок: A и B, а не только A ────────────────────────


def _touch(p, mtime=None):
    p.parent.mkdir(parents=True, exist_ok=True)
    import json

    auto = p.stem.endswith("_auto_l1")
    name = p.stem.removesuffix("_auto_l1")
    record = {
        ("experiment_id" if auto else "experiment_name"): name,
        ("tasks" if auto else "task_results"): [{"model_id": "test", "runs": [{"run_index": 0}]}],
    }
    p.write_text(json.dumps(record), encoding="utf-8")
    if mtime is not None:
        import os

        os.utime(p, (mtime, mtime))


def test_newest_experiments_covers_both_categories(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrate, "PRISM", tmp_path)
    res = tmp_path / "results"
    _touch(res / "experiment_A_20260101_000000.json")
    _touch(res / "experiment_A_20260102_000000.json")  # свежее по имени
    _touch(res / "experiment_B_20260101_000000.json")
    found = orchestrate.newest_experiments(release="prism-1.0-0626")
    assert set(found) == {"A", "B"}  # B больше не выпадает
    assert found["A"].name == "experiment_A_20260102_000000.json"  # свежайший A


def test_newest_autos_one_per_category(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrate, "PRISM", tmp_path)
    auto = tmp_path / "results" / "auto"
    _touch(auto / "experiment_A_20260101_000000_auto_l1.json", mtime=1000)
    _touch(auto / "experiment_A_20260102_000000_auto_l1.json", mtime=2000)  # новее по mtime
    _touch(auto / "experiment_B_20260101_000000_auto_l1.json", mtime=1500)
    autos = orchestrate.newest_autos(release="prism-1.0-0626")
    names = sorted(p.name for p in autos)
    assert names == [
        "experiment_A_20260102_000000_auto_l1.json",
        "experiment_B_20260101_000000_auto_l1.json",
    ]
    # category-фильтр newest_auto берёт только свою категорию
    assert (
        orchestrate.newest_auto("B", release="prism-1.0-0626").name
        == "experiment_B_20260101_000000_auto_l1.json"
    )


# ── частичный пересчёт: фильтр по ИМЕНИ модели, не по id ─────────────────────


class _NullRunner:
    """Раннер-заглушка: в этих тестах исполнение не нужно."""

    name = "null"

    def available(self) -> bool:
        return False

    def unavailable_reason(self) -> str:
        return "раннер в тесте не нужен"


def _roll(tmp_path, pairs):
    """Минимальный рулон: pairs = [(задача, id модели, имя модели), …].

    Генерации помечены success=False, поэтому оценка идёт коротким путём «N/A по всем
    осям» — скореры и инструменты не нужны, проверяется только отбор записей.
    """
    import json

    path = tmp_path / "experiment_A_20260101_000000.json"
    path.write_text(
        json.dumps(
            {
                "experiment_name": "experiment_A_20260101_000000",
                "task_results": [
                    {
                        "task_id": t,
                        "model_id": mid,
                        "model_name": mname,
                        "runs": [
                            {
                                "run_index": 0,
                                "response": "",
                                "response_hash": "",
                                "success": False,
                                "error": "канал недоступен",
                            }
                        ],
                    }
                    for t, mid, mname in pairs
                ],
            }
        ),
        encoding="utf-8",
    )
    return path


SPLIT_ID_ROLL = [
    ("A1", "z-ai/glm-4.7-flash", "GLM-4.7 Flash"),  # прежний канал доступа
    ("A1", "glm-4.7-flash", "GLM-4.7 Flash"),  # нынешний канал
    ("A1", "other/model", "Другая модель"),
]


def test_partial_rescore_filters_by_model_name_not_id(tmp_path, monkeypatch):
    """Модель под двумя id (смена канала) пересчитывается целиком.

    Фильтр по id промахивался: в каталоге нынешний id, а в корпусе остался прежний,
    и частичный пересчёт молча не трогал старую группу.
    """
    path = _roll(tmp_path, SPLIT_ID_ROLL)
    monkeypatch.setattr(orchestrate, "load_tasks", lambda release=None: [make_task(tmp_path)])
    monkeypatch.setattr(orchestrate, "_batch_diagnostics", lambda *a, **k: None)

    res = orchestrate.run(path, "core", _NullRunner(), model_names={"GLM-4.7 Flash"})

    assert [g["model_id"] for g in res["tasks"]] == ["z-ai/glm-4.7-flash", "glm-4.7-flash"]
    assert all(g["model_name"] == "GLM-4.7 Flash" for g in res["tasks"])


def test_partial_rescore_unknown_name_selects_nothing(tmp_path, monkeypatch):
    """Фильтр, не совпавший ни с чем, даёт пустой результат.

    Это предпосылка защиты в score_report: на пустом результате дозапись сохранила бы
    ВСЁ прежнее и отчиталась об успехе, поэтому там стоит явный отказ.
    """
    path = _roll(tmp_path, SPLIT_ID_ROLL)
    monkeypatch.setattr(orchestrate, "load_tasks", lambda release=None: [make_task(tmp_path)])
    monkeypatch.setattr(orchestrate, "_batch_diagnostics", lambda *a, **k: None)

    res = orchestrate.run(path, "core", _NullRunner(), model_names={"Нет такой модели"})

    assert res["tasks"] == []


# ── ось S кат. B: компилятор платформы упал на модуле ────────────────────────


def test_compiler_crash_scores_syntax_zero(const, proto, tmp_path, monkeypatch):
    """Сегфолт /CheckModules на модуле кандидата — модуль не компилируется, S=0.

    Раньше компилятор падал молча (код 139, лог пуст), харнесс читал пустой лог как «ошибок
    нет», сеанс тестов падал следом, и запись уходила в «инфраструктура, не измерено».
    """
    from harness.execute.onec.runner import OneCRunResult

    crash = OneCRunResult(
        status="candidate_error",
        compile_errors=["компилятор платформы аварийно завершился (код 139) — модуль не принят"],
        compiler_exit=139,
        infra_detail="модуль кандидата роняет компилятор платформы",
    )
    monkeypatch.setattr(orchestrate.onec, "available", lambda: True)
    monkeypatch.setattr(orchestrate, "_onec_run_for", lambda *a, **k: crash)
    task = make_task(tmp_path, category="B")
    score, detail = orchestrate._score_syntax(
        task, "Функция Ф() КонецФункции", proto, tmp_path, NO_INSTRUMENTS
    )
    assert score == 0
    assert detail["compiler_exit"] == 139
    assert "аварийно" in detail["errors"][0]


def test_score_progress_tracks_missing_generation(tmp_path, monkeypatch):
    import json

    path = _roll(tmp_path, SPLIT_ID_ROLL)
    monkeypatch.setattr(orchestrate, "load_tasks", lambda release=None: [make_task(tmp_path)])
    monkeypatch.setattr(orchestrate, "_batch_diagnostics", lambda *a, **k: None)
    monkeypatch.setenv("CI", "1")
    events = tmp_path / "score.jsonl"
    result = orchestrate.run(path, "core", _NullRunner(), event_path=events)
    rows = [json.loads(row) for row in events.read_text().splitlines()]
    done = [row for row in rows if row["event"] == "done"]
    assert len(done) == 3 and all(row["infra"] for row in done)
    assert all(r["runtime"]["python_version"] for g in result["tasks"] for r in g["runs"])
    assert all(row["scores"]["Q"] is None for row in done)
    assert [g["model_id"] for g in result["tasks"]] == [p[1] for p in SPLIT_ID_ROLL]


@pytest.mark.parametrize("category", ["A", "B"])
@pytest.mark.parametrize("meaning", [0, 4.9, 5, 10, None])
def test_skip_expensive_o_only_below_gate(category, meaning, const, proto, tmp_path, monkeypatch):
    from harness.schemas.profiles import TaskPerf

    task = make_task(tmp_path, category=category)
    task.perf = TaskPerf(sizes=[1, 2, 4], p_opt=0, call="{{ENTRY}}()", grow={})
    calls = []

    def measure(*args):
        calls.append("O")
        return 8, {}

    monkeypatch.setitem(orchestrate.SCORERS, "O", measure)
    monkeypatch.setitem(orchestrate.SCORERS, "S", lambda *args: (10, {}))
    monkeypatch.setitem(orchestrate.SCORERS, "M", lambda *args: (meaning, {}))
    monkeypatch.setitem(orchestrate.SCORERS, "P", lambda *args: (10, {}))
    scores, detail = orchestrate.score_candidate(
        task, "x", ALL_AXES, const, proto, tmp_path, NO_INSTRUMENTS
    )
    if meaning is not None and meaning < 5:
        assert calls == []
        assert detail["O"]["gated_by_m"] and detail["O"]["skipped"]
        assert scores["O"] is None
        if category == "B":
            assert scores["P"] == 10
            assert scores["Q"] == round((20 + meaning) / 3, 2)
    else:
        assert calls == ["O"]
        assert scores["O"] == 8


def test_duplicate_attempt_rejected_before_analyzer(tmp_path, monkeypatch):
    path = _roll(tmp_path, [SPLIT_ID_ROLL[0]] * 2)
    monkeypatch.setattr(orchestrate, "load_tasks", lambda release=None: [make_task(tmp_path)])
    monkeypatch.setattr(
        orchestrate, "_batch_diagnostics", lambda *a: pytest.fail("анализатор запущен")
    )
    with pytest.raises(ValueError, match="Дубликат"):
        orchestrate.run(path, "core", _NullRunner())


def test_analyzer_only_sees_current_selection(tmp_path, monkeypatch):
    path = _roll(tmp_path, [("A1", "a/b", "One"), ("A1", "a_b", "Two")])
    monkeypatch.setattr(orchestrate, "load_tasks", lambda release=None: [make_task(tmp_path)])
    monkeypatch.setattr(orchestrate, "PRISM", tmp_path)
    monkeypatch.setattr(orchestrate.bsl_ls, "available", lambda: True)
    import json

    record = json.loads(path.read_text())
    for group in record["task_results"]:
        group["runs"][0].update(success=True, response="Функция Пример()")
    path.write_text(json.dumps(record))
    monkeypatch.setattr(orchestrate, "score_candidate", lambda *args: ({"Q": 10}, {}))
    batches = []

    def analyze(src, out):
        batches.append({p.name for p in src.iterdir()})
        return {}

    monkeypatch.setattr(orchestrate.bsl_ls, "analyze", analyze)
    orchestrate.run(path, "core", _NullRunner())
    orchestrate.run(path, "core", _NullRunner(), model_names={"One"})
    assert len(batches[0]) == 2
    assert len(batches[1]) == 1
    assert batches[1] < batches[0]


def test_single_experiment_uses_same_release_as_batch(tmp_path, monkeypatch):
    import json

    monkeypatch.setattr(orchestrate, "PRISM", tmp_path)
    old = tmp_path / "results/experiment_B_20260101.json"
    new = tmp_path / "results/experiment_B_20261201.json"
    _touch(old)
    _touch(new)
    new.write_text(json.dumps(dict(json.loads(new.read_text()), release="other")))
    assert orchestrate.newest_experiment("B", release="prism-1.0-0626") == old
    assert orchestrate.newest_experiment("B", "other") == new
    assert orchestrate.newest_experiments("other") == {"B": new}
    with pytest.raises(SystemExit):
        orchestrate.newest_experiment("B", "absent")


def test_failed_attempt_without_response_preserves_other_runs(tmp_path, monkeypatch):
    import json

    path = _roll(tmp_path, [("A1", "m", "One")])
    data = json.loads(path.read_text())
    runs = data["task_results"][0]["runs"]
    del runs[0]["response"]
    runs.extend(dict(run_index=i, response=str(i)) for i in [1, 2])
    path.write_text(json.dumps(data))
    monkeypatch.setattr(orchestrate, "PRISM", tmp_path)
    monkeypatch.setattr(orchestrate, "load_tasks", lambda release=None: [make_task(tmp_path)])
    monkeypatch.setattr(orchestrate.bsl_ls, "available", lambda: True)

    def analyze(src, out):
        assert sorted(f.read_text() for f in src.iterdir()) == ["1", "2"]
        return {}

    monkeypatch.setattr(orchestrate.bsl_ls, "analyze", analyze)
    monkeypatch.setattr(
        orchestrate, "score_candidate", lambda task, code, *args: ({"Q": int(code)}, {})
    )
    result = orchestrate.run(path, "core", _NullRunner())
    assert [(r["run_index"], r["scores"]["Q"]) for r in result["tasks"][0]["runs"]] == [
        (0, None),
        (1, 1),
        (2, 2),
    ]


@pytest.mark.parametrize("meaning", [0, 10])
def test_optimization_emits_final_score_once_even_with_reordered_axes(
    meaning, const, proto, tmp_path, monkeypatch
):
    from harness.schemas.profiles import TaskPerf

    task = make_task(tmp_path)
    task.perf = TaskPerf(sizes=[1, 2], p_opt=0, call="{{ENTRY}}()")
    reordered = const.model_copy(update={"axes": {a: const.axes[a] for a in "OSMP"}})
    calls = []
    events = []
    monkeypatch.setitem(orchestrate.SCORERS, "M", lambda *a: (meaning, {}))
    monkeypatch.setitem(orchestrate.SCORERS, "O", lambda *a: (8, {"called": calls.append("O")}))
    instr = orchestrate.Instruments(
        axis_done=lambda axis, grade, detail: events.append((axis, grade))
    )
    scores, _ = orchestrate.score_candidate(task, "", {"M", "O"}, reordered, proto, tmp_path, instr)
    assert events == [("M", meaning), ("O", scores["O"])]
    assert calls == (["O"] if meaning else [])


def test_changed_response_rejected_before_analyzer(tmp_path, monkeypatch):
    import json

    from harness.generate.hashing import compute_hash

    path = _roll(tmp_path, [("A1", "m", "Model")])
    data = json.loads(path.read_text())
    data["task_results"][0]["runs"][0].update(
        success=True, response="Возврат 2;", response_hash=compute_hash("Возврат 1;")
    )
    path.write_text(json.dumps(data))
    monkeypatch.setattr(orchestrate, "load_tasks", lambda release=None: [make_task(tmp_path)])
    monkeypatch.setattr(
        orchestrate, "_batch_diagnostics", lambda *a: pytest.fail("анализатор запущен")
    )
    with pytest.raises(ValueError, match="хеш"):
        orchestrate.run(path, "core", _NullRunner())


@pytest.mark.parametrize("available", [True, False])
def test_onec_axes_share_availability_and_run(tmp_path, monkeypatch, const, proto, available):
    from unittest.mock import Mock

    for name in ("config_spec.yaml", "fixtures.yaml", "tests.bsl"):
        (tmp_path / name).touch()
    task = make_task(tmp_path, category="B")
    task.evaluation = TaskEvaluation(optimization_applicable=False)
    check = Mock(return_value=available)
    execute = Mock(
        return_value=orchestrate.onec.OneCRunResult(status="ok", passed=3, total=3, db_touched=True)
    )
    monkeypatch.setattr(orchestrate.onec, "available", check)
    monkeypatch.setattr(orchestrate.onec, "run_candidate", execute)
    scores, detail = orchestrate.score_candidate(
        task, "", ALL_AXES, const, proto, tmp_path, orchestrate.Instruments()
    )
    check.assert_called_once()
    assert execute.call_count == int(available)
    assert scores["Q"] == (10 if available else None)
    assert detail["coverage"] == {"measured": 3 if available else 0, "applicable": 3}


def test_parallel_rescores_do_not_share_work_files(tmp_path, monkeypatch):
    import json
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    path = _roll(tmp_path, [("A1", "m", "Model")])
    data = json.loads(path.read_text())
    data["task_results"][0]["runs"] = [{"run_index": 0, "response": "code"}]
    path.write_text(json.dumps(data))
    monkeypatch.setattr(orchestrate, "PRISM", tmp_path)
    monkeypatch.setattr(orchestrate, "load_tasks", lambda release=None: [make_task(tmp_path)])
    monkeypatch.setattr(orchestrate.bsl_ls, "available", lambda: False)
    barrier = Barrier(2)
    folders = []

    def score(task, code, axes, constitution, protocol, work_dir, instr):
        folders.append(work_dir)
        barrier.wait(timeout=10)
        return {"Q": 10}, {}

    monkeypatch.setattr(orchestrate, "score_candidate", score)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: orchestrate.run(path, "core", _NullRunner()), range(2)))
    assert results[0]["tasks"] == results[1]["tasks"]
    assert len(set(folders)) == 2


def test_events_cannot_overwrite_experiment(tmp_path):
    path = _roll(tmp_path, [("A1", "m", "Model")])
    before = path.read_bytes()
    with pytest.raises(ValueError, match="журнал"):
        orchestrate.run(path, "core", _NullRunner(), event_path=path)
    assert path.read_bytes() == before


def test_observer_cannot_modify_scores(tmp_path, monkeypatch):
    from unittest.mock import Mock

    from harness.evaluation import events

    taxonomy = Mock(wraps=events.load_error_taxonomy)
    monkeypatch.setattr(events, "load_error_taxonomy", taxonomy)
    observer = Mock()
    observer.on_event.side_effect = lambda event, **fields: fields["scores"].clear()
    stream = events.ScoreEvents(2, None, observer)
    run = {"scores": {"Q": None}, "detail": {}}
    for key in ("first", "second"):
        stream.finish(key, run)
    assert run["scores"] == {"Q": None}
    taxonomy.assert_called_once()
