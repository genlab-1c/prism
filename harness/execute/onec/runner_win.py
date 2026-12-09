"""Нативный раннер категории B: реальная 1С на бинарях Windows-хоста (без Docker).

Форк-патч PRISM под Windows (в апстрим не отправляется): апстримовый runner.py
умеет только docker (`available()` = есть docker + образ prism-onec:latest), которого
на этой машине нет. Здесь та же петля, но шаги 1С запускаются напрямую:

  CREATEINFOBASE → DESIGNER /LoadConfigFromFiles → /UpdateDBCfg → /CheckModules -Server
  → ENTERPRISE /C ПрогонТеста

Смысловая логика (вердикты, разбор result.txt, ось S, гейт «кандидат не компилируется →
ENTERPRISE не зовём») НЕ переопределяется: берётся из runner.py, чтобы нативный прогон
оставался измерением того же самого, а не другой операцией. Отличается только обвязка:
пути файловые Windows вместо /work/* внутри контейнера, таймауты через kill дерева
процесса вместо docker kill, техжурнал через logcfg.xml в conf-каталоге платформы
(на Windows это bin\\conf рядом с бинарём, а не /opt/1cv8t/conf контейнера).

Ключ кэша прогона содержит метку платформы (native-win:<версия>), поэтому нативный
прогон физически не может попасть в кэш docker-прогона и наоборот.

Переключается раннером по переменной окружения PRISM_ONEC_RUNNER=win (см. runner.py);
бинарь задаётся PRISM_ONEC_BIN. Имя PRISM_RUNNER не используем: его читает фабрика
harness/execute/runner.py (local | docker) для оси M категории A.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from harness.execute import measure_cache

if TYPE_CHECKING:  # только для статической проверки: рантайм-импорт runner держит _onec()
    from harness.execute.onec import runner as _runner_types


def _onec():
    """Поздний доступ к runner.py: там живёт смысловая логика измерения (вердикты, разбор
    result.txt, ось S). Импорт делаем функцией, а не строкой уровня модуля намеренно:
    runner.py в конце подключает ЭТОТ модуль (переключатель режима), и прямой импорт
    на уровне модуля дал бы циклический импорт, ломающий загрузку при порядке
    «сначала runner_win».
    """
    from harness.execute.onec import runner

    return runner

# Путь к бинарю платформы: по умолчанию известная локальная установка 8.3.27.x
# (получена административным извлечением, интерактивной установки 1С на машине нет).
DEFAULT_ONEC_BIN = os.environ.get(
    "PRISM_ONEC_BIN",
    r"C:\tools\1cv8\8.3.27.2342\Program Files 64\1cv8\8.3.27.2342\bin\1cv8.exe",
)

STEP_TIMEOUT_S = int(os.environ.get("PRISM_ONEC_STEP_TIMEOUT_S", "240"))
ENTERPRISE_TIMEOUT_S = int(os.environ.get("PRISM_ONEC_RUN_TIMEOUT_S", "120"))
# Замер оси O (perf_run): та же сессия ENTERPRISE, но на базе растущего размера и с
# широким техжурналом — она дороже корректностного прогона, поэтому и таймаут свой.
# В docker-скрипте замера этому шагу соответствует `timeout 120`, здесь запас больше:
# размер леса perf.sizes доходит до 80 объектов справочника плюс запись десятков мегабайт лога.
PERF_ENTERPRISE_TIMEOUT_S = int(os.environ.get("PRISM_ONEC_PERF_TIMEOUT_S", "240"))

# Метка «издания» прогона вместо DOCKER_IMAGE: нативный прогон — отдельная измерительная
# среда (своя версия платформы), её нельзя смешивать с опубликованным прогоном.
RUN_CACHE_VERSION = "win1"

# Имя модуля кандидата в собранной конфигурации (в runner.py тот же текст в CAND_CONTEXT).
CAND_NAME = "КодКандидата"

# Техжурнал корректностного прогона — аналог RUN_LOGCFG: ровно один факт, ходил ли код
# кандидата в базу. location подставляется файловый (в контейнере он /work/techlog).
LOGCFG_TEMPLATE = """<?xml version="1.0"?>
<config xmlns="http://v8.1c.ru/v8/tech-log">
  <log location="{location}" history="1">
    <event><eq property="Name" value="SDBL"/></event>
    <property name="Context"/>
  </log>
</config>
"""

# Общий на пользователя конфигурационный файл техжурнала сеансов 1С (standalone-клиент).
# Пишем/снимаем его вокруг сеанса тестов; действует он на весь процесс платформы, поэтому
# сеансы с техжурналом сериализуются замком (иначе параллельные кандидаты пишут чужой log).
_TL_LOCK = threading.Lock()


def onec_bin() -> str:
    return os.environ.get("PRISM_ONEC_BIN") or DEFAULT_ONEC_BIN


@lru_cache(maxsize=1)
def platform_tag() -> str:
    """Метка среды прогона: нативная 1С + версия из пути к бинарю (8.3.27.2342)."""
    m = re.search(r"(\d+\.\d+\.\d+\.\d+)", onec_bin())
    return f"native-win:{m.group(1) if m else 'unknown'}"


def available() -> bool:
    """Есть ли на хосте бинарь платформы, которым можно работать headless."""
    bin_path = Path(onec_bin())
    return bin_path.is_file()


def unavailable_reason() -> str:
    return (
        f"нет бинаря 1С по пути {onec_bin()} — задайте PRISM_ONEC_BIN "
        "(категория B пропущена)"
    )


def _kill_tree(pid: int) -> None:
    """Добить процесс и всё его дерево.

    1cv8.exe поднимает дочерние процессы; убитый только родитель оставляет висящую
    блокировку файловой ИБ (1Cv8.lck), и следующий прогон этой же задачи не стартует.
    """
    try:
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass


def _run_onec(
    args: list[str], timeout: int, out_file: Path | None = None
) -> tuple[int | None, bool]:
    """Один шаг платформы. Возвращает (код выхода, был ли таймаут).

    Логи шага идут в /Out-файл (как в docker-раннере); stdout/stderr глушим — GUI-приложение
    на Windows пишет в них редко, а чтение pipe может заблокировать завершение.
    """
    cmd = [onec_bin(), *[str(a) for a in args]]
    if out_file is not None:
        cmd += ["/Out", str(out_file)]
    verbose = os.environ.get("PRISM_ONEC_VERBOSE") == "1"
    if verbose:
        print("[onec-win] " + " ".join(cmd), file=sys.stderr, flush=True)
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:  # бинарь недоступен/закрыт другим прогоном
        return None, False
    try:
        code = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(proc.pid)
        time.sleep(1.0)  # дать системе снять блокировки ИБ
        return None, True
    return code, False


def _read(path: Path) -> str:
    # Чтение логов платформы: у runner.py уже есть обработка utf-8-sig и недоступного файла
    return _onec()._read(path)


def _db_touched(work_dir: Path) -> bool | None:
    return _onec()._db_touched(work_dir)


def _ib_conn(ib_dir: Path) -> str:
    """Строка подключения файловой ИБ.

    Locale задаём явно: сообщения компилятора и тестов разбираются регэкспами по РУССКОМУ
    тексту (см. _COMPILE_RE и metrics/error_taxonomy.yaml). На машине с английским Windows
    без Locale лента сообщений окажется английской — ось S молчит, P не классифицируется.
    """
    return f"File={ib_dir};Locale=ru_RU;"


_empty_cfg_lock = threading.Lock()


def _empty_cfg_cache() -> Path | None:
    """Выгрузка пустой конфигурации — общий кэш (work/_onec/empty-cfg), как в runner.py.

    Платформа делает её один раз на машину: CREATEINFOBASE учебной ИБ + DumpConfigToFiles.
    """
    from harness.loaders import PRISM

    cache_root = PRISM / "work" / "_onec"
    cache = cache_root / "empty-cfg"
    if (cache / "Configuration.xml").exists():
        return cache
    with _empty_cfg_lock:
        if (cache / "Configuration.xml").exists():  # двойная проверка под замком
            return cache
        cache_root.mkdir(parents=True, exist_ok=True)
        ib0 = cache_root / "ib0"
        if ib0.exists():
            shutil.rmtree(ib0, ignore_errors=True)
        code, timed_out = _run_onec(
            ["CREATEINFOBASE", _ib_conn(ib0)], STEP_TIMEOUT_S, cache_root / "create.log"
        )
        if timed_out or code not in (0, None) or not ib0.exists():
            return None
        code, timed_out = _run_onec(
            [
                "DESIGNER",
                "/IBConnectionString",
                _ib_conn(ib0),
                "/DumpConfigToFiles",
                cache,
                "/Quit",
            ],
            STEP_TIMEOUT_S * 2,
            cache_root / "dump.log",
        )
        return cache if (cache / "Configuration.xml").exists() and not timed_out else None


def _clean(work_dir: Path) -> None:
    """Стереть следы предыдущего прогона этой же рабочей папки.

    ИБ обязана быть чистой: LoadConfigFromFiles поверх прошлой базы оставил бы объекты
    предыдущего кандидата, и тесты мерили бы не ту конфигурацию.
    """
    for name in ("ib", "techlog"):
        target = work_dir / name
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
    for name in (
        "result.txt",
        "check.log",
        "check.rc",
        "enterprise.rc",
        "load.log",
        "upd.log",
        "create.log",
        "ent.log",
        "perf_steps.txt",
    ):
        target = work_dir / name
        if target.exists():
            try:
                target.unlink()
            except OSError:
                pass
    (work_dir / "techlog").mkdir(parents=True, exist_ok=True)


def _tl_conf_dirs() -> list[Path]:
    """Каталоги, где платформа Windows читает logcfg.xml (проверено перебором, work/_tl_matrix.py).

    Сработали ровно два: conf-каталог рядом с бинарём платформы (он привязан к её версии)
    и общий ProgramData/1C/1cv8/conf. ОТВЕРГНУТЫ эмпирически: conf рядом с каталогом версий
    (буквальный аналог /opt/1cv8t/conf из контейнера), сам bin, AppData/1C/1cv8/conf,
    AppData/1C/1cv8, каталог ИБ. Ключей запуска и переменных среды, включающих техжурнал,
    в бинарях платформы нет (просмотрены полные списки строк 1cv8.exe, 1cv8c.exe,
    techsys.dll, rserver.dll); реестровых ключей 1C на машине тоже нет — путь только
    через этот файл.
    """
    bin_dir = Path(onec_bin()).parent
    return [bin_dir / "conf", Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "1C" / "1cv8" / "conf"]


def _tl_conf_dir() -> Path | None:
    """Рабочий conf-каталог платформы: уже существующий, иначе создаём первый из списка."""
    dirs = _tl_conf_dirs()
    for cand in dirs:
        try:
            if cand.is_dir():
                return cand
        except OSError:
            continue
    try:
        dirs[0].mkdir(parents=True, exist_ok=True)
        return dirs[0]
    except OSError:
        return None


def _tech_log_session(
    work_dir: Path, run: callable, cfg_text: str | None = None
) -> tuple[int | None, bool]:
    """Выполнить сеанс тестов с включённым техжурналом и вернуть конфиг на место.

    Возвращает (код выхода 1С, включался ли техжурнал). Без конфига сеанс всё равно идёт:
    тесты проверятся, но ось P останется «не проверено» (_db_touched вернёт None) — это
    честный результат, а не выдуманный.

    Замок сериализует такие сеансы: logcfg.xml один на установку платформы, и параллельные
    прогоны писали бы события в лог последнего записавшегося кандидата. Соседние файлы
    каталога (conf.cfg) не трогаем; уже существующий чужой logcfg.xml сохраняем и
    восстанавливаем — каталог принадлежит машине, не нам.

    location указывает прямо на work_dir/techlog: платформа пишет туда 1cv8_<PID>/<YYMMDDHH>.log,
    и апстримовые _db_touched() и perf_run._parse_db_ops() находят его своим rglob без правок.

    cfg_text — готовый текст конфига (для замера оси O его даёт perf_run: широкий профиль
    «все события / все свойства»). По умолчанию берётся узкий LOGCFG_TEMPLATE: корректностному
    прогону нужен ровно один факт — ходил ли код кандидата в базу.
    """
    cfg_dir = _tl_conf_dir()
    if cfg_dir is None:
        return run(), False
    cfg_path = cfg_dir / "logcfg.xml"
    if cfg_text is None:
        cfg_text = LOGCFG_TEMPLATE.format(location=str(work_dir / "techlog"))
    with _TL_LOCK:
        try:
            foreign = cfg_path.read_bytes() if cfg_path.exists() else None
        except OSError:
            foreign = None
        try:
            cfg_path.write_text(cfg_text, encoding="utf-8")
        except OSError:
            return run(), False
        try:
            code = run()
        finally:
            try:
                if foreign is None:
                    cfg_path.unlink()
                else:
                    cfg_path.write_bytes(foreign)
            except OSError:
                pass
        return code, True


def _kill_stale_1cv8() -> int:
    """Добить осиротевшие процессы 1С прошлых прогонов prism. Возвращает число убитых.

    Убитый по таймауту шаг убивает дерево по PID, но детаченные дети дерева (родитель
    уже умер) taskkill /T не достаёт: осиротевший 1cv8.exe продолжает держать блокировку
    файловой ИБ (1Cv8.lck), и следующий CREATEINFOBASE/DESIGNER по этой же папке молча
    висит до таймаута — так самоотравлялся прогон 26.11 («create=0, load=timeout, …»
    при здоровой платформе). Ищем по маркеру пути work/ репозитория в cmdline: чужие
    сеансы 1С в маркер не попадают. Предполагается сериализация прогонов (--concurrency 1):
    при параллельных кандидатах зачистка убила бы живой процесс соседа.
    """
    from harness.loaders import PRISM

    marker = str(PRISM / "work").replace("'", "''")
    script = (
        "Get-CimInstance Win32_Process -Filter \"Name LIKE '1cv8%'\" "
        f"| Where-Object {{ $_.CommandLine -like '*{marker}*' }} "
        "| ForEach-Object { Stop-Process -Id $_.ProcessId -Force "
        "-ErrorAction SilentlyContinue; $_.ProcessId }"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        return 0
    return sum(1 for tok in proc.stdout.split() if tok.strip().isdigit())


def _drop_stale_logcfg() -> bool:
    """Снять stale logcfg.xml, оставленный прерванным score-процессом prism.

    _tech_log_session пишет конфиг и восстанавливает его в finally, но если убит сам
    python-процесс score, восстановления не будет: platform-wide logcfg остаётся
    указывать в (уже несуществующий) techlog дерева prism, и каждый шаг платформы
    пишет в него — замедление и хвосты. Удаляем ТОЛЬКО если location указывает в
    work/ prism (чужой конфиг каталогу не принадлежит нам — не трогаем); копию
    сохраняем в work/ с меткой времени. Возвращает True, если файл снят.
    """
    from harness.loaders import PRISM

    cfg_dir = _tl_conf_dir()
    if cfg_dir is None:
        return False
    cfg_path = cfg_dir / "logcfg.xml"
    try:
        text = cfg_path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return False
    if str(PRISM / "work") not in text:
        return False
    backup = PRISM / "work" / f"logcfg_stale_{time.strftime('%Y%m%d_%H%M%S')}.xml"
    try:
        shutil.copy2(cfg_path, backup)
        cfg_path.unlink()
        return True
    except OSError:
        return False


def _startup_cleanup() -> str | None:
    """Зачистка хвостов убитых прогонов перед новым кандидатом; текст для infra_detail.

    Зовётся после кэш-выхода run_candidate: если все прогоны кэшированы, 1С не
    вызывается, и чистить нечего (а PowerShell-вызов стоит ~1 с).
    """
    killed = _kill_stale_1cv8()
    dropped = _drop_stale_logcfg()
    if not killed and not dropped:
        return None
    return (
        f"зачистка хвостов прогона: осиротевших 1cv8={killed}"
        + (", stale logcfg.xml снят (копия в work/)" if dropped else "")
    )


def run_candidate(
    candidate_code: str, task_dir: Path, work_dir: Path, entry_patterns: list[str]
) -> _runner_types.OneCRunResult:
    """Полный прогон одного кандидата B нативной 1С: сборка → база → исполнение → вердикт."""
    onec = _onec()
    from harness.execute.onec.assemble import assemble_run_config

    entry = onec.detect_entry_point(candidate_code, entry_patterns)
    work_dir.mkdir(parents=True, exist_ok=True)

    # Кэш сырья прогона — та же схема, что в docker-раннере: логи и result.txt по ключу
    # (код + файлы задачи + точка входа + метка платформы), балл выводится заново.
    ckey = _run_key(candidate_code, task_dir, entry)
    cached = measure_cache.get(ckey) if ckey else None
    if cached is not None:
        for name, text in (
            ("check.log", cached.get("check", "")),
            ("result.txt", cached.get("result", "")),
            ("load.log", cached.get("load", "")),
            ("check.rc", cached.get("check_rc", "")),
            ("enterprise.rc", cached.get("ent_rc", "")),
        ):
            (work_dir / name).write_text(text, encoding="utf-8")
        out = onec._verdict(work_dir, entry, timed_out=False, db_touched=cached.get("db"))
        out.run_key = ckey or ""
        return out

    empty_cfg = work_dir / "empty-cfg"
    if not (empty_cfg / "Configuration.xml").exists():
        cache = _empty_cfg_cache()
        if cache is None:
            return onec.OneCRunResult(
                status="infra_error",
                entry_point=entry,
                infra_detail="не удалось выгрузить пустую конфигурацию нативной 1С (кэш)",
            )
        shutil.copytree(cache, empty_cfg, dirs_exist_ok=True)

    cleanup_note = _startup_cleanup()

    # result_path — файловый путь Windows: обработчик пишет его модулем Текст.Записать,
    # /work/result.txt из контейнера здесь недостижим.
    assemble_run_config(
        task_dir,
        candidate_code,
        entry or onec.ENTRY_PLACEHOLDER,
        empty_cfg,
        work_dir / "run-cfg",
        result_path=str(work_dir / "result.txt"),
    )

    _clean(work_dir)
    conn = _ib_conn(work_dir / "ib")
    timed_out = False
    steps: list[str] = []

    def note(label: str, code: int | None, timeout_hit: bool) -> None:
        steps.append(f"{label}={'timeout' if timeout_hit else code}")

    # 1) чистая файловая ИБ под этого кандидата
    code, t1 = _run_onec(["CREATEINFOBASE", conn], STEP_TIMEOUT_S, work_dir / "create.log")
    note("create", code, t1)
    timed_out |= t1
    if not (work_dir / "ib").exists():
        return onec.OneCRunResult(
            status="infra_error",
            entry_point=entry,
            infra_detail=f"CREATEINFOBASE не создал ИБ ({'; '.join(steps)}); "
            f"create.log: {_read(work_dir / 'create.log')[:300]}",
        )

    # 2) загрузка конфигурации прогона
    code, t2 = _run_onec(
        ["DESIGNER", "/IBConnectionString", conn, "/LoadConfigFromFiles", work_dir / "run-cfg", "/Quit"],
        STEP_TIMEOUT_S,
        work_dir / "load.log",
    )
    note("load", code, t2)
    timed_out |= t2

    # 3) обновление конфигурации базы — обязательный шаг (без него объектов в базе нет)
    code, t3 = _run_onec(
        ["DESIGNER", "/IBConnectionString", conn, "/UpdateDBCfg", "/Quit"],
        STEP_TIMEOUT_S,
        work_dir / "upd.log",
    )
    note("update", code, t3)
    timed_out |= t3

    # 4) компиляция модулей → ось S. Строго после UpdateDBCfg; ошибки кандидата всплывают,
    # даже если UpdateDBCfg споткнулся (шаги не соединяем «и», как в docker-скрипте).
    code, t4 = _run_onec(
        ["DESIGNER", "/IBConnectionString", conn, "/CheckModules", "-Server", "/Quit"],
        STEP_TIMEOUT_S,
        work_dir / "check.log",
    )
    note("check", code, t4)
    timed_out |= t4
    check_code = 124 if t4 else (code if code is not None else None)
    if check_code is not None:
        (work_dir / "check.rc").write_text(str(check_code), encoding="utf-8")

    # 5) исполнение тестов — только если точка входа найдена И модуль кандидата компилируется
    # (быстрее и честнее: сломанный модуль Тесты не создаст result.txt, и вина кандидата
    # стала бы «инфраструктурой»). Проверка «КодКандидата в check.log» — ровный аналог
    # `grep -q 'КодКандидата' /work/check.log` из docker-скрипта: компилятор ругается на
    # модуль по полному адресу {ОбщийМодуль.КодКандидата.Модуль}, его отсутствие = чисто.
    if entry is not None and CAND_NAME not in _read(work_dir / "check.log"):

        def launch() -> int | None:
            code, t5 = _run_onec(
                ["ENTERPRISE", "/IBConnectionString", conn, "/C", "ПрогонТеста"],
                ENTERPRISE_TIMEOUT_S,
                work_dir / "ent.log",
            )
            note("enterprise", code, t5)
            ent_code = 124 if t5 else code
            if ent_code is not None:
                (work_dir / "enterprise.rc").write_text(str(ent_code), encoding="utf-8")
            return code

        _, tl_on = _tech_log_session(work_dir, launch)
        if not tl_on:
            # техжурнал не удалось включить: ось P будет «не проверено», это видно в детали
            note("techlog", "off", False)
        time.sleep(1.0)  # result.txt пишется модулем Текст.Записать перед выходом сеанса

    res = onec._verdict(work_dir, entry, timed_out)
    if steps:
        res.infra_detail = (res.infra_detail + " | " if res.infra_detail else "") + ", ".join(steps)
    if cleanup_note:
        res.infra_detail = (res.infra_detail + " | " if res.infra_detail else "") + cleanup_note
    res.run_key = ckey or ""
    if ckey and not timed_out:  # таймаут — свойство машины, его не кэшируем
        measure_cache.put(
            ckey,
            {
                "check": _read(work_dir / "check.log"),
                "result": _read(work_dir / "result.txt"),
                "load": _read(work_dir / "load.log")[:2000],
                "check_rc": _read(work_dir / "check.rc"),
                "ent_rc": _read(work_dir / "enterprise.rc"),
                "db": _db_touched(work_dir),
            },
        )
    return res


def _run_key(candidate_code: str, task_dir: Path, entry: str | None) -> str | None:
    """Ключ прогона, как в runner.py, но вместо DOCKER_IMAGE — метка нативной платформы."""
    try:
        parts = [RUN_CACHE_VERSION, candidate_code, entry or "", platform_tag()]
        for name in ("config_spec.yaml", "fixtures.yaml", "tests.bsl"):
            parts.append(_read(task_dir / name))
        parts.append((Path(__file__).parent / "assemble.py").read_text(encoding="utf-8"))
        return measure_cache.key("onec_run", *parts)
    except OSError:
        return None


# ─────────────────────────────────────────────────────────────────────────────────
# Ось O (походы в СУБД): нативная замена контейнера замера perf_run._run_container.
# Замер отличается от корректностного прогона только профилем техжурнала и размером базы:
# та же собранная конфа, та же команда ENTERPRISE /C ПрогонТеста, но tests.bsl подменён
# на замерочный харнесс (perf.call), а logcfg — широкий («все события, все свойства»),
# потому что счётчики строк (Rows=) и кадров DBV8DBEng в узком конфиге не появляется.
# ─────────────────────────────────────────────────────────────────────────────────


def _perf_logcfg(work_dir: Path) -> str | None:
    """Текст logcfg для сеанса замера: широкий конфиг perf_run, но с файловым location.

    perf_run пишет профиль замера в work_dir/logcfg.xml сам (он часть смысла замера и
    входит в разбор), и менять в нём разрешено РОВНО одно поле: Windows-платформа читает
    logcfg только из conf-каталога, а лог обязан лечь в work_dir/techlog — оттуда его
    подбирает апстримовый _parse_db_ops своим rglob. Фильтры (All, ne Name) не трогаем:
    от них зависит, какие кадры увидит парсер, а записанный результат кэшируется по
    профилю задачи, а не по тексту конфига.
    """
    try:
        text = (work_dir / "logcfg.xml").read_text(encoding="utf-8-sig")
    except OSError:
        return None
    location = str(work_dir / "techlog")
    # Замена через функцию, а не строкой: в обратном ссылочном шаблоне backslash из
    # виндового пути (C:\Users\...\n80\techlog) читался бы как escape группы.
    return re.sub(r'location="[^"]*"', lambda m: f'location="{location}"', text, count=1)


def perf_container(work_dir: Path) -> None:
    """Собрать базу размера n и прогнать сессию замера с включённым на неё техжурналом.

    Те же шаги, что в docker-скрипте замера: чистая ИБ → LoadConfigFromFiles → UpdateDBCfg
    → logcfg в conf-каталог → ENTERPRISE /C ПрогонТеста. /CheckModules здесь не нужен:
    корректность кандидата к этому моменту уже проверена корректностным прогоном, а в
    docker-скрипте замера компиляции тоже нет.

    Исключения не глотаем только там, где их глотает апстрим: таймаут конкретного шага
    здесь — аналог `timeout 120` ВНУТРИ docker-скрипта, он не поднимается, а остаётся как
    пустой/рваный техжурнал, и _parse_db_ops честно сообщает TECHLOG_EMPTY (не кэшируется).
    Диагностика шагов пишется в perf_steps.txt — его никто не читает, он для разбора руками.
    """
    _clean(work_dir)
    conn = _ib_conn(work_dir / "ib")
    steps: list[str] = []

    code, t = _run_onec(["CREATEINFOBASE", conn], STEP_TIMEOUT_S, work_dir / "create.log")
    steps.append(f"create={'timeout' if t else code}")
    if not (work_dir / "ib").exists():
        # ИБ нет → дальше идти не за чем; техжурнал останется пустым, ось O станет N/A
        (work_dir / "perf_steps.txt").write_text("; ".join(steps), encoding="utf-8")
        return

    code, t = _run_onec(
        ["DESIGNER", "/IBConnectionString", conn, "/LoadConfigFromFiles", work_dir / "run-cfg", "/Quit"],
        STEP_TIMEOUT_S,
        work_dir / "load.log",
    )
    steps.append(f"load={'timeout' if t else code}")

    code, t = _run_onec(
        ["DESIGNER", "/IBConnectionString", conn, "/UpdateDBCfg", "/Quit"],
        STEP_TIMEOUT_S,
        work_dir / "upd.log",
    )
    steps.append(f"update={'timeout' if t else code}")

    def launch() -> int | None:
        code, t = _run_onec(
            ["ENTERPRISE", "/IBConnectionString", conn, "/C", "ПрогонТеста"],
            PERF_ENTERPRISE_TIMEOUT_S,
            work_dir / "ent.log",
        )
        steps.append(f"enterprise={'timeout' if t else code}")
        return code

    _, tl_on = _tech_log_session(work_dir, launch, cfg_text=_perf_logcfg(work_dir))
    steps.append("techlog=on" if tl_on else "techlog=off")
    time.sleep(2.0)  # дождаться закрытия файла техжурнала и result.txt (как sleep 2 в скрипте)
    (work_dir / "perf_steps.txt").write_text("; ".join(steps), encoding="utf-8")
