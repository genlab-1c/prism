"""Тесты кэша сырых замеров (harness/execute/measure_cache.py + врезки в раннеры).

Кэш ускоряет пересчёт, но обязан быть НЕВИДИМЫМ для результата: те же входы — тот же ответ,
другие входы — новый замер. Ошибка здесь тиха и опасна (подменит сырьё), поэтому ключ и
границы кэширования закреплены тестами.
"""

from __future__ import annotations

import subprocess

import pytest

from harness.execute import measure_cache as mc
from harness.execute.runner import ExecResult, LocalRunner


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Каталог кэша изолирован общим conftest; здесь только гасим внешнее выключение."""
    monkeypatch.delenv("PRISM_NO_CACHE", raising=False)


# ── ключ ─────────────────────────────────────────────────────────────────────


def test_same_input_same_key():
    assert mc.key("run", "текст", "образ") == mc.key("run", "текст", "образ")


@pytest.mark.parametrize(
    "parts",
    [
        ("run", "другой текст", "образ"),
        ("run", "текст", "другой образ"),
        ("check", "текст", "образ"),
    ],
)
def test_any_input_change_changes_key(parts):
    """Ключ обязан меняться от кода кандидата, версии инструмента и вида замера."""
    assert mc.key(*parts) != mc.key("run", "текст", "образ")


def test_roundtrip_and_miss():
    k = mc.key("run", "текст", "образ")
    assert mc.get(k) is None
    mc.put(k, {"stdout": "ok"})
    assert mc.get(k) == {"stdout": "ok"}


def test_disabled_by_env(monkeypatch):
    """PRISM_NO_CACHE=1 — способ перепроверить движок на живую, минуя сохранённое."""
    k = mc.key("run", "текст", "образ")
    mc.put(k, {"stdout": "ok"})
    monkeypatch.setenv("PRISM_NO_CACHE", "1")
    assert mc.get(k) is None


# ── врезка в раннер ──────────────────────────────────────────────────────────


def _fake_run(calls, stdout="вывод", rc=0):
    def run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, rc, stdout=stdout, stderr="")

    return run


def test_second_identical_run_skips_the_engine(tmp_path, monkeypatch):
    """Тот же скрипт второй раз — движок не зовём, ответ берём сохранённый."""
    script = tmp_path / "cand.os"
    script.write_text("Функция Ф() КонецФункции", encoding="utf-8")
    calls: list = []
    monkeypatch.setattr(subprocess, "run", _fake_run(calls))
    r = LocalRunner()
    first = r.run_os(script)
    second = r.run_os(script)
    assert len(calls) == 1
    assert (first.stdout, first.rc) == (second.stdout, second.rc)


def test_changed_script_is_measured_again(tmp_path, monkeypatch):
    """Код кандидата изменился — старый ответ не подходит, считаем заново."""
    script = tmp_path / "cand.os"
    script.write_text("Функция Ф() КонецФункции", encoding="utf-8")
    calls: list = []
    monkeypatch.setattr(subprocess, "run", _fake_run(calls))
    r = LocalRunner()
    r.run_os(script)
    script.write_text("Функция Другая() КонецФункции", encoding="utf-8")
    r.run_os(script)
    assert len(calls) == 2


def test_timeout_is_not_cached(tmp_path, monkeypatch):
    """Таймаут — свойство загруженной машины, а не входа: сохранять его нельзя."""
    script = tmp_path / "cand.os"
    script.write_text("Функция Ф() КонецФункции", encoding="utf-8")
    calls: list = []

    def boom(cmd, **kw):
        calls.append(cmd)
        raise subprocess.TimeoutExpired(cmd, 1)

    monkeypatch.setattr(subprocess, "run", boom)
    r = LocalRunner()
    assert r.run_os(script).timed_out is True
    assert r.run_os(script).timed_out is True
    assert len(calls) == 2  # второй раз снова пробуем, а не отдаём «таймаут» из кэша


def test_check_and_run_do_not_share_a_key(tmp_path, monkeypatch):
    """Разбор и исполнение — разные замеры одного файла, путать их нельзя."""
    script = tmp_path / "cand.os"
    script.write_text("Функция Ф() КонецФункции", encoding="utf-8")
    calls: list = []
    monkeypatch.setattr(subprocess, "run", _fake_run(calls))
    r = LocalRunner()
    r.run_os(script)
    r.check_os(script)
    assert len(calls) == 2


def test_codestat_restores_counter_file(tmp_path, monkeypatch):
    """Замер оптимальности отдаёт ещё и файл счётчиков — из кэша он тоже обязан появиться."""
    script = tmp_path / "cand.operf.os"
    script.write_text("Функция Ф() КонецФункции", encoding="utf-8")
    stat = tmp_path / "out" / "cand.operf.json"
    calls: list = []

    def run(cmd, **kw):
        calls.append(cmd)
        stat.parent.mkdir(parents=True, exist_ok=True)
        stat.write_text('{"счётчики": 1}', encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout="PRISM_O_OK", stderr="")

    monkeypatch.setattr(subprocess, "run", run)
    r = LocalRunner()
    r.run_os_codestat(script, stat)
    stat.unlink()
    res = r.run_os_codestat(script, stat)
    assert len(calls) == 1
    assert res.stdout == "PRISM_O_OK"
    assert stat.read_text(encoding="utf-8") == '{"счётчики": 1}'


def test_result_is_identical_to_a_live_run(tmp_path, monkeypatch):
    """Кэш невидим для результата: поля ExecResult совпадают с живым прогоном."""
    script = tmp_path / "cand.os"
    script.write_text("Функция Ф() КонецФункции", encoding="utf-8")
    monkeypatch.setattr(subprocess, "run", _fake_run([], stdout="ответ движка", rc=3))
    r = LocalRunner()
    live = r.run_os(script)
    from_cache = r.run_os(script)
    assert from_cache == ExecResult(stdout="ответ движка", stderr="", rc=3, timed_out=False)
    assert live == from_cache


# ── нагрузочный замер кат. B (самый дорогой прогон) ──────────────────────────


def test_perf_key_covers_everything_that_changes_the_measurement(tmp_path):
    """Размер базы, код кандидата и профиль нагрузки обязаны входить в ключ.

    Замер поднимает базу растущего размера и пишет техжурнал — дороже всех прочих.
    Путаница ключей тут означала бы, что счётчики одной задачи приписаны другой.
    """
    from harness.execute.onec.perf_run import _perf_key

    d = tmp_path / "task"
    d.mkdir()
    (d / "config_spec.yaml").write_text("catalogs: {}", encoding="utf-8")
    base = _perf_key("Функция Ф() КонецФункции", d, {"sizes": [20, 80]}, 20, "Ф")
    assert base
    assert base != _perf_key("Функция Ф() КонецФункции", d, {"sizes": [20, 80]}, 80, "Ф")
    assert base != _perf_key("Функция Ф() Возврат 1; КонецФункции", d, {"sizes": [20, 80]}, 20, "Ф")
    assert base != _perf_key("Функция Ф() КонецФункции", d, {"sizes": [20, 99]}, 20, "Ф")
    (d / "config_spec.yaml").write_text("catalogs: {Номенклатура: {}}", encoding="utf-8")
    assert base != _perf_key("Функция Ф() КонецФункции", d, {"sizes": [20, 80]}, 20, "Ф")


def test_perf_result_survives_the_round_trip():
    """Из кэша обязан вернуться тот же результат, а не обеднённый."""
    from harness.execute.onec.perf_run import DbOpsResult

    r = DbOpsResult(size=80, ok=True, cand_sdbl=62, cand_reg_reads=62, cand_rows=140)
    assert DbOpsResult(**r.model_dump()) == r


def test_perf_key_does_not_depend_on_the_module_source():
    """Ключ не хешит исходник своего модуля: иначе кэш обнулялся от правки комментария.

    Смысл замера версионируется явно (PERF_CACHE_VERSION), и поднимать версию надо руками,
    когда меняется сборка базы или разбор техжурнала. Первая редакция брала весь файл, и
    948 сохранённых замеров пропадали ни за что.
    """
    from pathlib import Path

    from harness.execute.onec import perf_run

    src = Path(perf_run.__file__).read_text(encoding="utf-8")
    d = Path(perf_run.__file__).parent  # каталог с assemble.py — он в ключе остаётся
    k = perf_run._perf_key("код", d, {"sizes": [20]}, 20, "Ф")
    assert k and src not in (k or "")
    # версия смысла — часть ключа: подняли её, старые замеры больше не подходят
    old = perf_run.PERF_CACHE_VERSION
    try:
        perf_run.PERF_CACHE_VERSION = "999"
        assert perf_run._perf_key("код", d, {"sizes": [20]}, 20, "Ф") != k
    finally:
        perf_run.PERF_CACHE_VERSION = old


def test_cpu_budget_is_part_of_the_key(tmp_path, monkeypatch):
    """Тот же скрипт при другом бюджете — другой исход, значит и ключ другой.

    Пойман на живом прогоне: кэш вернул результат вчерашнего лимита, и «исчерпал бюджет»
    выглядело как «уложился». Бюджет обязан входить в ключ.
    """
    script = tmp_path / "cand.os"
    script.write_text("Функция Ф() КонецФункции", encoding="utf-8")
    calls: list = []
    monkeypatch.setattr(subprocess, "run", _fake_run(calls))
    r = LocalRunner()
    r.run_os(script, timeout=3)
    r.run_os(script, timeout=60)
    assert len(calls) == 2


def test_onec_keys_follow_fixture_output_and_load_size(tmp_path, monkeypatch):
    from harness.execute.onec import assemble, perf_run, runner

    (tmp_path / "fixtures.yaml").write_text("{}", encoding="utf-8")
    from harness import PRISM

    task = PRISM / "tasks/prism-1/1.0/category_b/B1_stock_balances/task.yaml"
    (tmp_path / "task.yaml").write_bytes(task.read_bytes())

    def keys():
        profile = {"grow": {"catalog": {"name": "Товары"}}}
        return (
            runner._run_key("код", tmp_path, "Ф"),
            perf_run._perf_key("код", tmp_path, profile, 2, "Ф"),
        )

    original = assemble.generate_fixtures_module
    base = keys()
    assert all(base) and base == keys()
    monkeypatch.setattr(
        assemble, "generate_fixtures_module", lambda fx: original(fx) + "\nЗаписать();"
    )
    changed = keys()
    assert all(changed) and changed[0] != base[0] and changed[1] != base[1]

    def only_grown(fx):
        items = fx.get("catalogs", {}).get("Товары", [])
        return original(fx) + ("\nЗаписать();" if len(items) == 2 else "")

    monkeypatch.setattr(assemble, "generate_fixtures_module", only_grown)
    assert keys() == (base[0], changed[1])


@pytest.mark.parametrize("module", ["assemble", "build_config"])
def test_onec_assembly_tracks_logic_but_ignores_formatting(tmp_path, monkeypatch, module):
    from harness.execute.onec import cache

    src = tmp_path / "builder.py"
    monkeypatch.setattr(getattr(cache, module), "__file__", str(src))
    src.write_text("x = 1", encoding="utf-8")
    base = cache.assembly_inputs(tmp_path)
    src.write_text("# описание\nx=1\n", encoding="utf-8")
    assert cache.assembly_inputs(tmp_path) == base
    src.write_text("x = 2", encoding="utf-8")
    assert cache.assembly_inputs(tmp_path) != base


def test_concurrent_writers_do_not_share_temporary_files(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from pathlib import Path
    from threading import Barrier

    key = mc.key("same", "input")
    target = mc.CACHE_DIR / key[:2] / f"{key}.json"
    sync = Barrier(4, timeout=10)
    original = Path.replace

    def publish(path, destination):
        if destination == target:
            sync.wait()
        return original(path, destination)

    monkeypatch.setattr(Path, "replace", publish)
    records = [{"id": i, "text": "данные" * (i + 1)} for i in range(4)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda value: mc.put(key, value), records))
    assert mc.get(key) in records
    assert list(target.parent.iterdir()) == [target]


def test_atomic_output_keeps_previous_json_on_error(tmp_path):
    from harness.utils.json_io import write_json_atomic

    path = tmp_path / "result.json"
    write_json_atomic(path, {"ok": True})
    before = path.read_bytes()
    with pytest.raises(TypeError):
        write_json_atomic(path, {"bad": object()})
    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]


def test_bundle_is_reproducible_after_parallel_export(tmp_path, monkeypatch):
    import gzip
    from concurrent.futures import ThreadPoolExecutor

    monkeypatch.setattr(mc, "BUNDLE", tmp_path / "artifacts.jsonl.gz")
    records = {"two": {"rc": 2}, "one": {"rc": 1}}
    mc.bundle_write(records)
    expected = mc.BUNDLE.read_bytes()
    assert gzip.decompress(expected)
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(mc.bundle_write, [records] * 8)) == [2] * 8
    assert mc.BUNDLE.read_bytes() == expected
    assert mc.bundle_get("two") == records["two"]
    assert list(tmp_path.iterdir()) == [mc.BUNDLE]
