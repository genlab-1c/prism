"""Наблюдения из техжурнала без запуска 1С."""

from pathlib import Path

import pytest

from harness.execute.onec.lock_trace import lock_before_balance_read
from harness.execute.onec.perf_run import TECHLOG_EMPTY, _parse_db_ops
from harness.execute.onec.runner import _verdict
from harness.execute.onec.techlog import database_evidence

MARKER = "Документ.СписаниеТоваров.МодульОбъекта"
LOCK = (
    "12:34.000001-1,TLOCK,3,Regions=AccumRg64.DIMS,"
    "Locks='AccumRg64.DIMS Exclusive Fld65=53:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',Context='"
    + MARKER
    + " : 10'\n"
)
READ = "".join(
    (
        "12:34.000002-1,SDBL,3,Sdbl='SELECT Fld67Balance FROM AccumRgT68 "
        "UNION ALL SELECT Fld67Balance FROM AccumRg64 WHERE Fld65 = 53:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',Context='",
        MARKER,
        " : 12'\n",
    )
)


def _trace(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "techlog" / "test.log"
    p.parent.mkdir()
    p.write_text(text, encoding="utf-8")
    return tmp_path


def test_lock_precedes_balance_read(tmp_path):
    root = _trace(tmp_path, LOCK + READ)
    assert lock_before_balance_read(root, MARKER) is True
    assert database_evidence(root, MARKER)[0] is True


def test_read_precedes_lock(tmp_path):
    root = _trace(tmp_path, READ + LOCK)
    assert lock_before_balance_read(root, MARKER) is False


def test_lock_on_other_warehouse_does_not_cover_read(tmp_path):
    wrong_lock = LOCK.replace(
        "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
    )
    root = _trace(tmp_path, wrong_lock + READ)
    assert lock_before_balance_read(root, MARKER) is False


def test_tlock_alone_is_not_database_access(tmp_path):
    root = _trace(tmp_path, LOCK)
    assert lock_before_balance_read(root, MARKER) is None
    assert database_evidence(root, MARKER)[0] is False


@pytest.mark.parametrize(
    "statement,context,expected",
    [
        ("INSERT INTO Reference31", "Тесты", False),
        ("INSERT INTO Reference31", "КодКандидата.Модуль", True),
        ("INSERT InfoRg18", "КодКандидата.Модуль", True),
        ("UPDATE AccumRgT70", "КодКандидата.Модуль", True),
        ("UPDATE Document9", "КодКандидата.Модуль", True),
        ("DELETE FROM InfoRg18", "КодКандидата.Модуль", True),
        ("INSERT INTO TmpTable1", "КодКандидата.Модуль", False),
        ("SELECT * FROM Reference31", "КодКандидата.Модуль", False),
    ],
)
def test_write_attribution(tmp_path, statement, context, expected):
    assert database_evidence(tmp_path, "КодКандидата.Модуль")[1] is None
    logs = tmp_path / "techlog"
    logs.mkdir()
    (logs / "test.log").write_text(
        f"00:08.195001-994,SDBL,3,Sdbl='{statement}',Rows=1,Context='test\n{context}'\n"
    )
    assert database_evidence(tmp_path, "КодКандидата.Модуль")[1] is expected


def test_legacy_log_has_no_write_evidence(tmp_path):
    logs = tmp_path / "techlog"
    logs.mkdir()
    (logs / "test.log").write_text("00:08.195001-994,SDBL,3,Context='КодКандидата.Модуль'")
    assert database_evidence(tmp_path, "КодКандидата.Модуль")[1] is None


def test_matching_dimensions_must_belong_to_same_lock(tmp_path):
    item = "54:" + "b" * 32
    other = "54:" + "c" * 32
    lock = LOCK.replace("',Context", f" Fld66={other}',Context")
    wrong = lock.replace("a" * 32, "d" * 32).replace(other, item)
    read = READ.replace("',Context", f" AND Fld66 = {item}',Context")
    assert lock_before_balance_read(_trace(tmp_path, lock + wrong + read), MARKER) is False


def test_in_requires_every_item(tmp_path):
    first, second = "54:" + "b" * 32, "54:" + "c" * 32
    lock = LOCK.replace("',Context", f" Fld66={first}',Context")
    read = READ.replace("',Context", f" AND Fld66 IN ({first}, {second})',Context")
    root = _trace(tmp_path, lock + read)
    assert lock_before_balance_read(root, MARKER) is False
    (root / "techlog/test.log").write_text(lock + lock.replace(first, second) + read)
    assert lock_before_balance_read(root, MARKER) is True


def test_rotation_preserves_order_in_same_process(tmp_path):
    root = _trace(tmp_path, READ)
    (root / "techlog/earlier.log").write_text(LOCK)
    assert lock_before_balance_read(root, MARKER) is True


def test_ignore_other_event_context(tmp_path):
    unrelated = LOCK.replace(MARKER, "Тесты") + LOCK.replace("TLOCK", "EXCP")
    assert lock_before_balance_read(_trace(tmp_path, unrelated + READ), MARKER) is False


def test_db_write_is_independent_of_property_order(tmp_path):
    event = f"12:34.000002-1,SDBL,3,Context='{MARKER} : 2',Sdbl='UPDATE Document42'\n"
    assert database_evidence(_trace(tmp_path, event), MARKER) == (True, True)


def test_context_must_be_stack_frame(tmp_path):
    text = (
        f"12:34.000002-1,SDBL,3,Sdbl='UPDATE Document42,Context=''{MARKER}''',"
        f"Context='Тесты.Модуль : 4 : {MARKER}.Вызов()'\n"
    )
    root = _trace(tmp_path, text)
    assert database_evidence(root, MARKER) == (False, False)
    assert _parse_db_ops(root, 1, MARKER).cand_sdbl == 0


def test_rows_and_registers_are_not_counted_from_context(tmp_path):
    text = (
        "12:34.000002-1,DBV8DBEng,3,Sql='SELECT 1',Rows=2,"
        "Context='Документ.СписаниеТоваров.МодульОбъекта : 4 : FROM _AccumRg11,Rows=12'\n"
    )
    data = _parse_db_ops(_trace(tmp_path, text), 1, MARKER)
    assert (data.cand_dbeng, data.cand_rows, data.cand_reg_reads) == (1, 2, 0)


def test_empty_log_is_unknown(tmp_path):
    root = _trace(tmp_path, "")
    assert database_evidence(root, MARKER) == (None, None)
    assert _parse_db_ops(root, 2).note == TECHLOG_EMPTY
    assert lock_before_balance_read(root, MARKER) is None


def test_unknown_cached_access_is_not_inferred_from_old_log(tmp_path):
    root = _trace(tmp_path, READ)
    (root / "result.txt").write_text("PASSED=0;TOTAL=1;")
    assert _verdict(root, "Ф", False, candidate_marker=MARKER).db_touched is None


def test_warehouse_filter_allows_item_specific_movement_locks(tmp_path):
    lock = LOCK.replace("',Context", " Fld66=54:" + "b" * 32 + "',Context")
    assert lock_before_balance_read(_trace(tmp_path, lock + READ), MARKER) is True


def test_unrelated_lock_dimension_is_inconclusive(tmp_path):
    lock = LOCK.replace("Fld65", "Fld66")
    assert lock_before_balance_read(_trace(tmp_path, lock + READ), MARKER) is None


def test_lock_for_entire_register(tmp_path):
    lock = LOCK.replace(" Fld65=53:" + "a" * 32, "")
    assert lock_before_balance_read(_trace(tmp_path, lock + READ), MARKER) is True


def test_cached_run_restores_observations_without_local_logs(tmp_path, monkeypatch):
    from harness.execute.onec import runner

    monkeypatch.setattr(runner, "read_task_yaml", lambda path: {"lock_order_check": True})
    monkeypatch.setattr(runner, "_run_key", lambda *args: "key")
    monkeypatch.setattr(
        runner.measure_cache,
        "get",
        lambda key: {
            "result": "PASSED=1;TOTAL=1;",
            "db": True,
            "sdbl_write_v1": False,
            "lock_before_read": False,
        },
    )
    result = runner.run_candidate("Процедура Тест()", tmp_path, tmp_path, ["Тест"])
    assert result.db_touched is True
    assert result.db_write_observed is False
    assert result.lock_check_required and result.lock_before_read is False


def test_perf_timeout_retries_incomplete_cache_only(tmp_path, monkeypatch):
    import subprocess

    from harness.execute.onec import perf_run

    cache = {"key": {"size": 8, "ok": False}}
    monkeypatch.setattr(perf_run.measure_cache, "enabled", lambda: True)
    monkeypatch.setattr(perf_run.measure_cache, "get", cache.get)
    monkeypatch.setattr(perf_run.measure_cache, "put", cache.__setitem__)
    monkeypatch.setattr(perf_run, "_perf_key", lambda *a: "key")
    monkeypatch.setattr(perf_run, "read_task_yaml", lambda *a: {})
    monkeypatch.setattr(perf_run, "detect_entry_point", lambda *a, **k: "Ф")
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setattr(perf_run, "_empty_cfg_cache", lambda: empty)
    monkeypatch.setattr(perf_run, "_synth_perf_task", lambda *a: tmp_path)
    monkeypatch.setattr(perf_run, "assemble_run_config", lambda *a, **k: None)

    calls = []

    def execute(work):
        calls.append(work)
        if len(calls) == 1:
            raise subprocess.TimeoutExpired("docker", 10)
        _trace(work, READ)
        (work / "result.txt").write_text("PASSED=1;TOTAL=1;perf")

    monkeypatch.setattr(perf_run, "_run_container", execute)

    def measure(folder):
        return perf_run.measure_db_ops("", tmp_path, {}, 8, tmp_path / folder, [])

    assert measure("first").unmeasured == "timeout"
    assert cache["key"] == {"size": 8, "ok": False}
    assert measure("second").ok
    assert measure("third").ok
    assert len(calls) == 2
