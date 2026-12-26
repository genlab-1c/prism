"""Прогон кандидата категории B против реальной 1С (синтетическая база, headless).

Петля (каждый шаг проверен исполнением):
 1. detect_entry_point — имя функции кандидата (та же детекция, что в категории A);
 2. assemble_run_config — база из config_spec.yaml + КодКандидата + Тесты + триггер;
 3. CREATEINFOBASE → /LoadConfigFromFiles → /UpdateDBCfg (обязателен);
 4. ENTERPRISE /C ПрогонТеста под Xvfb → обработчик пишет result.txt и выходит;
 5. parse_result — "PASSED=n;TOTAL=m;<лог>" → структура для скореров M/P.

Режим v1 — docker (образ с учебной 1С, без сети). Бинарь платформы на хосте
не предполагается. ВАЖНО: result.txt в контейнере пишется root'ом — раннер сам
делает chmod в том же контейнере (грабля «Permission denied → выглядит как пусто»).
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import threading
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel

from harness.bank.task_yaml import read_task_yaml
from harness.execute import measure_cache
from harness.execute.docker import image_available, run_container
from harness.execute.environment import current
from harness.execute.onec.assemble import CAND_CONTEXT, module_marker
from harness.execute.onec.cache import assembly_inputs
from harness.execute.onec.lock_trace import lock_before_balance_read
from harness.execute.onec.techlog import database_evidence
from harness.utils import diagnostics as diag
from harness.utils.bsl import select_entry_point

# Путь к бинарю учебного клиента — версия НЕ зашита: находим его глобом в рантайме внутри
# контейнера (подставляется в bash -c). Работает с образом любой версии 1С и не зависит от
# PATH (в части старых образов PATH к бинарю битый).
ONEC_BIN = '"$(ls /opt/1cv8t/x86_64/*/1cv8t 2>/dev/null | head -1)"'
STEP_TIMEOUT_S = 180  # на каждый шаг конфигуратора (DESIGNER) или клиента 1С
RESULT_RE = re.compile(r"PASSED=(\d+);TOTAL=(\d+);?(.*)", re.DOTALL)

# Сколько символов лога теста кладём в запись прогона. Классификация идёт по ПОЛНОМУ
# логу (обрезка ниже по течению), но аудит читает сохранённое, и на 500 символах
# сообщения рвались на полуслове («Синтаксическа», «Поле не») — балл P по данным
# перепроверить было нельзя.
LOG_LIMIT = 4000

# Версия СМЫСЛА корректностного прогона: поднимать, когда меняется состав сохраняемых
# артефактов или скрипт контейнера. Сам скрипт в ключ не хешится — он длинный и правится
# по мелочам, а вот его СУТЬ (что мы измеряем) версионируется здесь.
RUN_CACHE_VERSION = "4"  # Атрибуция SDBL по кадрам Context, признаки записи и порядка блокировки.

# Для задач с контролем блокировки дополнительно нужны TLOCK и состав измерений.
RUN_LOGCFG = """<?xml version="1.0"?>
<config xmlns="http://v8.1c.ru/v8/tech-log">
  <log location="/work/techlog" history="1">
    <event><eq property="Name" value="SDBL"/></event>
    <property name="Context"/>
    <property name="Sdbl"/>
  </log>
</config>
"""
RUN_LOGCFG_LOCK = """<?xml version="1.0"?>
<config xmlns="http://v8.1c.ru/v8/tech-log">
  <log location="/work/techlog" history="1">
    <event><eq property="Name" value="SDBL"/></event>
    <event><eq property="Name" value="TLOCK"/></event>
    <property name="All"/>
  </log>
</config>
"""


@lru_cache(maxsize=1)
def platform_subclasses() -> tuple[dict, ...]:
    """Подклассы платформенной ошибки: к какой оси она на самом деле относится.

    Маркер говорит «сломалось при обращении к платформе», но не говорит ЧТО. Под общим
    «Ошибка при вызове метода контекста (Выполнить)» лежат две разные вещи: обращение к
    несуществующему полю или таблице (это знание метаданных, ось P) и кривой текст запроса
    (это авторство кода, по конституции ось M). Считать второе провалом P значит наказывать
    дважды: запрос не выполнился → тест провалился → M уже упала.
    Порядок правил важен: частное выше общего.
    """
    from harness.score.metrics import load_error_taxonomy

    return tuple(load_error_taxonomy().get("platform_subclasses") or [])


def platform_verdict(segment: str) -> str:
    """Что этот тест сказал про знание метаданных: "fault" | "clean" | "unverified".

    fault      — упал на обращении к метаданным (ось P наказывается);
    unverified — упал ДО того, как платформа дошла до имён (запрос не разобрался
                 грамматически): свидетельства нет ни за, ни против;
    clean      — всё остальное, включая неверный ответ и общие ошибки BSL: обращения
                 к метаданным состоялись, значит ось P их подтверждает.

    Различие fault/unverified существует, чтобы не заменить одну неправду другой.
    Просто перестать считать кривой запрос провалом P мало: тест тогда попадёт в
    ЧИСЛИТЕЛЬ чистых, и запись получит P=10 «все обращения к метаданным отработали»,
    хотя ни одного обращения не проверялось. На корпусе это ровно 6 записей, прыгающих
    с 0 на 10. Честно — выбросить такой тест из знаменателя.
    """
    low = segment.lower()
    if not any(p.lower() in low for p in platform_error_markers()):
        return "clean"
    rule = platform_subclass(segment)
    if rule is None or rule.get("axis") == "P":
        return "fault"
    return "clean" if rule.get("metadata_reached", True) else "unverified"


def platform_subclass(segment: str) -> dict | None:
    """Первое совпадение в таксономии, общее для скорера и аудита."""
    for rule in platform_subclasses():
        if any(m in segment for m in rule.get("match") or []):
            return rule
    return None


@lru_cache(maxsize=1)
def platform_error_markers() -> tuple[str, ...]:
    """Маркеры платформенной ошибки в логе теста — сигнал оси P (обращение к метаданным),
    в отличие от просто неверного ответа (это ось M).

    Список живёт в metrics/error_taxonomy.yaml: пороги и словари — данные, не код.
    """
    from harness.score.metrics import load_error_taxonomy

    markers = load_error_taxonomy().get("platform_error_markers") or []
    if not markers:
        raise ValueError(
            "metrics/error_taxonomy.yaml: пустой platform_error_markers — "
            "без маркеров ось P объявит чистыми все тесты подряд"
        )
    return tuple(markers)


class OneCRunResult(BaseModel):
    """Итог прогона одного кандидата B.

    Статусы различают ВИНУ (важно для гейтинга «нет инструмента → None, не 0»):
      ok              — прогон состоялся, passed/total валидны (вкл. 0/N);
      no_entry        — в коде кандидата нет функции (вина кандидата → 0);
      candidate_error — прогон не дал результата, и компиляция модуля кандидата
                        падает (вина кандидата → 0);
      no_result       — прогон не дал результата, кандидат компилируется —
                        похоже на инфраструктуру (→ None, «не измерено»);
      infra_error     — инфраструктура развалилась явно (→ None).
    """

    status: str  # ok | no_entry | candidate_error | no_result | infra_error
    passed: int = 0
    total: int = 0
    log: str = ""  # хвост result.txt: FAIL'ы и исключения тестов
    platform_errors: list[str] = []  # сработавшие маркеры платформенных ошибок
    platform_error_tests: int = 0  # сколько тестов упало именно платформенной ошибкой
    # Ключ сырья в хранилище замеров (results/.measure_cache). По нему любая запись
    # оценок разворачивается обратно в артефакты прогона: check.log, result.txt, коды
    # завершения. Без него сырьё приходилось воспроизводить новым прогоном 1С.
    run_key: str = ""
    # Обращался ли КОД КАНДИДАТА к данным хоть раз за сеанс (по техжурналу, события SDBL
    # с «КодКандидата.Модуль» в Context). None = техжурнала нет (старая запись кэша или
    # сеанс не стартовал). Ось P без этого не отличает «метаданные в порядке» от «до базы
    # не дошли»: см. RUN_LOGCFG.
    db_touched: bool | None = None
    db_write_observed: bool | None = None  # Оператор записи мог быть отменён транзакцией.
    lock_check_required: bool = False  # задача требует блокировку до чтения остатков
    lock_before_read: bool | None = None  # TLOCK+SDBL: True, False или нет свидетельства
    # Тесты, не давшие свидетельства об именах метаданных: запрос не разобрался
    # грамматически, до проверки имён платформа не дошла. Не «чисто» и не «провал» —
    # выбрасываются из знаменателя доли оси P (см. platform_verdict).
    unverified_tests: int = 0
    compile_error_lines: list[int] = []  # строки ошибок компиляции модуля кандидата (ось S)
    compile_errors: list[str] = []  # тексты ошибок компилятора (диагностика)
    entry_point: str | None = None
    infra_detail: str = ""  # диагностика инфраструктурных падений
    # Аварийный код завершения /CheckModules (139 = сегфолт). Компилятор платформы падает на
    # некоторых модулях кандидатов и не пишет ни байта в лог; без кода это неотличимо от
    # «ошибок нет». Наблюдалось на `Вызвать Исключение` двумя словами (1С 8.3.27).
    compiler_exit: int | None = None


def image_name() -> str:
    runtime = current()
    if runtime:
        return runtime.profile.platform.image
    from harness.bank.conditions import load_conditions

    return load_conditions().environment.platform.image


def _image_id() -> str:
    """В рамках оценки все обращения используют уже проверенный образ."""
    runtime = current()
    if runtime and runtime.image_id:
        return runtime.image_id
    return _cached_image(image_name())


@lru_cache(maxsize=8)
def _cached_image(tag: str) -> str:
    return _inspect_image(tag)


def _inspect_image(tag: str) -> str:
    result = subprocess.run(
        ["docker", "image", "inspect", "--format", "{{.Id}}", tag],
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    identity = result.stdout.strip()
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", identity):
        raise ValueError("Docker не вернул ID образа 1С")
    return identity


def image_ref() -> str:
    """В отсутствие Docker разрешаем вычисление тестовых ключей без запуска образа."""
    try:
        return _image_id()
    except (OSError, subprocess.SubprocessError):
        return image_name()


@lru_cache(maxsize=1)
def _platform_build(image: str) -> str:
    result = run_container(
        [
            "--pull=never",
            "--read-only",
            "--entrypoint",
            "/bin/sh",
            image,
            "-c",
            'set -- /opt/1cv8t/x86_64/*/1cv8t; test "$#" -eq 1 && test -x "$1" && dirname "$1"',
        ],
        prefix="onec-version",
        timeout=20,
    )
    match = re.fullmatch(r"/opt/1cv8t/x86_64/(8\.\d+\.\d+\.\d+)", result.stdout.strip())
    if result.returncode or not match:
        raise ValueError("В образе должна быть одна установленная сборка 1С")
    return match[1]


def verify_platform(profile) -> dict:
    platform = profile.platform
    try:
        image = _inspect_image(platform.image)
        actual = _platform_build(image)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(f"Не удалось проверить сборку 1С в {platform.image}") from exc
    if not actual.startswith(platform.version + ".") or (
        platform.build and actual != platform.build
    ):
        raise ValueError(
            f"{profile.id}: требуется 1С {platform.build or platform.version}, обнаружена {actual}"
        )
    return dict(profile=profile.id, platform_version=platform.version, build=actual, image_id=image)


def available() -> bool:
    """Docker + образ с платформой на месте."""
    return image_available(image_ref())


def unavailable_reason() -> str:
    return f"нет docker или образа {image_name()} (учебная 1С) — категория B пропущена"


_empty_cfg_lock = threading.Lock()


def _empty_cfg_cache() -> Path | None:
    """Выгрузка пустой конфигурации — общий кэш (work/_onec/empty-cfg)."""
    from harness import PRISM

    cache_root = PRISM / "work" / "_onec" / image_ref().replace(":", "-")
    cache = cache_root / "empty-cfg"
    if (cache / "Configuration.xml").exists():
        return cache
    with _empty_cfg_lock:  # под параллелизмом общий кэш собираем
        if (cache / "Configuration.xml").exists():  # один раз (двойная проверка под замком)
            return cache
        cache_root.mkdir(parents=True, exist_ok=True)
        res = _in_container(
            cache_root,
            (
                f"xvfb-run-1c {ONEC_BIN} CREATEINFOBASE 'File=/work/ib0;Locale=ru_RU;' >/dev/null 2>&1; "
                f"xvfb-run-1c {ONEC_BIN} DESIGNER /IBConnectionString 'File=/work/ib0;' "
                f"/DumpConfigToFiles /work/empty-cfg >/dev/null 2>&1; "
                f"chmod -R a+rwX /work/empty-cfg /work/ib0 2>/dev/null; "
                f"test -f /work/empty-cfg/Configuration.xml && echo OK || echo FAIL"
            ),
            STEP_TIMEOUT_S * 2,
        )
        return cache if "OK" in res.stdout else None


def _in_container(work_dir: Path, script: str, timeout: int) -> subprocess.CompletedProcess:
    """Запустить платформу в контейнере с примонтированным рабочим каталогом."""
    # Лимиты ресурсов контейнера — опционально через env (полезно при параллельных
    # прогонах, чтобы 1С-клиенты не выели всю память). По умолчанию НЕ заданы →
    # поведение бит-в-бит как раньше. Нехватка лимита = «не измерено», не неверный балл.
    limits: list[str] = []
    if os.environ.get("PRISM_ONEC_MEMORY"):
        limits += ["--memory", os.environ["PRISM_ONEC_MEMORY"]]
    if os.environ.get("PRISM_ONEC_CPUS"):
        limits += ["--cpus", os.environ["PRISM_ONEC_CPUS"]]
    return run_container(
        [*limits, "-v", f"{work_dir}:/work", image_ref(), "bash", "-lc", script],
        prefix="onec",
        timeout=timeout,
    )


# Имя-заглушка для сборки, когда точки входа нет: тестам нужно ЧТО-ТО подставить вместо
# {{ENTRY}}, иначе модуль Тесты не компилируется. Сам кандидат от этого не меняется.
ENTRY_PLACEHOLDER = "ТочкаВходаНеНайдена"

# Английские ключевые слова BSL принимает наравне с русскими, и модели их пишут: модуль с
# `function ИмяФункции(...) Экспорт` компилируется без замечаний. Детектор, знавший только
# русские слова, такую рабочую функцию не находил — прогон падал в no_entry, M и P в ноль.
SUB_RE = re.compile(
    r"^\s*(?:Функция|Процедура|Function|Procedure)\s+([\wа-яА-ЯёЁ]+)\s*\(",
    re.MULTILINE | re.IGNORECASE,
)


def detect_entry_point(code: str, patterns: list[str], *, document: bool = False) -> str | None:
    """Платформа вызывает обработчик документа по имени. Подставлять помощник нельзя."""
    return select_entry_point(SUB_RE.findall(code), patterns, fallback=not document)


def run_candidate(
    candidate_code: str, task_dir: Path, work_dir: Path, entry_patterns: list[str]
) -> OneCRunResult:
    """Полный прогон одного кандидата B: сборка → база → исполнение → результат."""
    from .assemble import assemble_run_config

    diag.log.debug("onec_started")

    task_meta = read_task_yaml(task_dir / "task.yaml")
    object_document = task_meta.get("candidate_object_document")
    entry = detect_entry_point(candidate_code, entry_patterns, document=bool(object_document))
    # Точки входа нет — прогон НЕ отменяем: компилятор 1С должен высказаться о модуле.
    # Раньше здесь стоял возврат до контейнера, и ось S выводилась из пустого списка
    # ошибок — «компилируется без ошибок» про модуль, которого компилятор не видел.
    # Тесты при этом звать нечего, поэтому ENTERPRISE ниже пропускается: иначе сломанный
    # модуль Тесты не создаст result.txt и вина кандидата станет «инфраструктурой».
    work_dir.mkdir(parents=True, exist_ok=True)

    # Прогон 1С — самая дорогая операция бенчмарка (поднимается информационная база).
    # Его ВХОД — код кандидата плюс файлы задачи; правка протокола или скорера вход не меняет,
    # поэтому сырьё прогона (логи и result.txt) берём из кэша, а балл выводим заново.
    lock_check = bool(task_meta.get("lock_order_check"))
    candidate_marker = module_marker(object_document)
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
        out = _verdict(
            work_dir,
            entry,
            timed_out=False,
            db_touched=cached.get("db"),
            candidate_marker=candidate_marker,
        )
        out.db_write_observed = cached.get("sdbl_write_v1")
        out.run_key = ckey or ""
        out.lock_check_required = lock_check
        out.lock_before_read = cached.get("lock_before_read") if lock_check else None
        return out

    # 1) пустая конфа-базис: выгружается платформой ОДИН раз на машину
    #    (общий кэш в work/), в work_dir кандидата попадает копией — иначе
    #    каждый кандидат платит ~50с за идентичную выгрузку.
    empty_cfg = work_dir / "empty-cfg"
    if not (empty_cfg / "Configuration.xml").exists():
        cache = _empty_cfg_cache()
        if cache is None:
            return OneCRunResult(
                status="infra_error",
                entry_point=entry,
                infra_detail="не удалось выгрузить пустую конфигурацию (кэш)",
            )
        shutil.copytree(cache, empty_cfg, dirs_exist_ok=True)

    # 2) сборка прогонной конфы (на хосте, чистый Python)
    assemble_run_config(
        task_dir, candidate_code, entry or ENTRY_PLACEHOLDER, empty_cfg, work_dir / "run-cfg"
    )

    # 3) база + компиляция (S) + исполнение (M/P) — один вызов контейнера.
    # /CheckModules даёт ось S (ошибки модуля КодКандидата); если кандидат не
    # компилируется — ENTERPRISE не запускаем (быстрее и честно: M/P = 0).
    # На ENTERPRISE свой timeout 90: чужой дефект не должен висеть.
    # CheckModules проверяет конфигурацию БД → строго ПОСЛЕ UpdateDBCfg; оба
    # безусловно после успешного load (через ;), чтобы ошибки кандидата всплыли,
    # даже если UpdateDBCfg споткнулся. ENTERPRISE — только при чистой компиляции.
    (work_dir / "logcfg.xml").write_text(
        RUN_LOGCFG_LOCK if lock_check else RUN_LOGCFG, encoding="utf-8"
    )
    script = (
        f"rm -rf /work/ib /work/result.txt /work/check.log /work/check.rc /work/enterprise.rc "
        f"/work/techlog; mkdir -p /work/techlog; "
        f"xvfb-run-1c {ONEC_BIN} CREATEINFOBASE 'File=/work/ib;Locale=ru_RU;' >/dev/null 2>&1 && "
        f"xvfb-run-1c {ONEC_BIN} DESIGNER /IBConnectionString 'File=/work/ib;' "
        f"/LoadConfigFromFiles /work/run-cfg /Out /work/load.log >/dev/null 2>&1 && {{ "
        f"xvfb-run-1c {ONEC_BIN} DESIGNER /IBConnectionString 'File=/work/ib;' "
        f"/UpdateDBCfg /Out /work/upd.log >/dev/null 2>&1; "
        f"xvfb-run-1c {ONEC_BIN} DESIGNER /IBConnectionString 'File=/work/ib;' "
        f"/CheckModules -Server /Out /work/check.log >/dev/null 2>&1; echo $? > /work/check.rc; "
        + (
            f"if grep -Fq {shlex.quote(compile_prefix(candidate_marker))} /work/check.log 2>/dev/null; then true; else "
            # Техжурнал включаем ТОЛЬКО на сеанс тестов: конфигуратор нам не интересен,
            # а logcfg действует на весь процесс платформы.
            f"cp /work/logcfg.xml /opt/1cv8t/conf/logcfg.xml 2>/dev/null; "
            f"timeout 90 xvfb-run-1c {ONEC_BIN} ENTERPRISE /IBConnectionString 'File=/work/ib;' "
            f"/C ПрогонТеста >/dev/null 2>&1; echo $? > /work/enterprise.rc; "
            f"sleep 2; rm -f /opt/1cv8t/conf/logcfg.xml 2>/dev/null; fi; "
            if entry is not None
            else ""
        )
        + "}; chmod -R a+rwX /work 2>/dev/null; true"
    )
    timed_out = False
    try:
        _in_container(work_dir, script, STEP_TIMEOUT_S * 3)
    except subprocess.TimeoutExpired:
        timed_out = True

    touched, written = database_evidence(work_dir, candidate_marker)
    res = _verdict(
        work_dir, entry, timed_out, db_touched=touched, candidate_marker=candidate_marker
    )
    res.db_write_observed = written
    res.lock_check_required = lock_check
    if lock_check and res.status == "ok":
        res.lock_before_read = lock_before_balance_read(work_dir, candidate_marker)
    res.run_key = ckey or ""
    missing_evidence = res.status == "ok" and (
        touched is None or (lock_check and res.lock_before_read is None)
    )
    if (
        ckey
        and not timed_out
        and not missing_evidence
        and res.status not in {"infra_error", "no_result"}
    ):
        # Сбой окружения не свойство кандидата: повторный запуск должен попытаться снова.
        measure_cache.put(
            ckey,
            {
                "check": _read(work_dir / "check.log"),
                "result": _read(work_dir / "result.txt"),
                "load": _read(work_dir / "load.log")[:2000],
                "check_rc": _read(work_dir / "check.rc"),
                "ent_rc": _read(work_dir / "enterprise.rc"),
                # В кеше остаются только признаки, без текста запросов.
                "db": res.db_touched,
                "sdbl_write_v1": res.db_write_observed,
                "lock_before_read": res.lock_before_read,
            },
        )
    return res


def _run_key(candidate_code: str, task_dir: Path, entry: str | None) -> str | None:
    """Ключ прогона: код кандидата + файлы задачи + точка входа + версия платформы и сборки.

    Общие зависимости сборки и BSL фикстур учитывает assembly_inputs.
    """
    try:
        parts = [RUN_CACHE_VERSION, candidate_code, entry or "", image_ref()]
        for name in ("config_spec.yaml", "fixtures.yaml", "tests.bsl"):
            parts.append(_read(task_dir / name))
        task_meta = read_task_yaml(task_dir / "task.yaml")
        if document := task_meta.get("candidate_object_document"):
            parts.append(module_marker(document))
        if task_meta.get("lock_order_check"):
            parts.append("lock_order_check")
        parts.extend(assembly_inputs(task_dir))
        return measure_cache.key("onec_run", *parts)
    except OSError:
        return None


def _verdict(
    work_dir: Path,
    entry: str | None,
    timed_out: bool,
    db_touched: bool | None = None,
    candidate_marker: str = CAND_CONTEXT,
) -> OneCRunResult:
    """Разобрать артефакты прогона в вердикт. Один путь и для живого прогона, и для кэша.

    Отсутствие свидетельства в кеше нельзя восполнять логами предыдущего запуска.
    """
    # ось S — ошибки компиляции модуля кандидата (компилятор 1С, не статика)
    lines, errors = _parse_compile_log(_read(work_dir / "check.log"), candidate_marker)
    check_rc = _read_rc(work_dir / "check.rc")
    if not lines and check_rc:  # компилятор упал молча: лог пуст, код аварийный
        msg = f"компилятор платформы аварийно завершился (код {check_rc}) — модуль не принят"
        return OneCRunResult(
            status="candidate_error",
            entry_point=entry,
            compile_errors=[msg],
            compiler_exit=check_rc,
            log=msg,
            infra_detail="модуль кандидата роняет компилятор платформы",
        )
    if lines:  # не компилируется → вина кандидата
        return OneCRunResult(
            status="candidate_error",
            entry_point=entry,
            compile_error_lines=lines,
            compile_errors=errors,
            log="; ".join(errors[:3])[:500],
            infra_detail="модуль кандидата не компилируется",
        )

    if entry is None:  # модуль собрался, но звать нечего → вина кандидата, оси M и P = 0
        return OneCRunResult(status="no_entry", infra_detail="не найдена точка входа кандидата")

    # компилируется → M/P из result.txt
    result_file = work_dir / "result.txt"
    if result_file.exists():
        res = parse_result(result_file.read_text(encoding="utf-8-sig", errors="replace"), entry)
        res.db_touched = db_touched  # факт из техжурнала: добрался ли код до данных
        return res

    detail = "таймаут прогона" if timed_out else "result.txt не создан"
    ent_rc = _read_rc(work_dir / "enterprise.rc")
    if ent_rc:
        detail += f"; сеанс 1С завершился с кодом {ent_rc}"
    return OneCRunResult(
        status="no_result",
        entry_point=entry,
        infra_detail=f"{detail}; load.log: {_read(work_dir / 'load.log')[:200]}",
    )


def _read_rc(path: Path) -> int | None:
    """Код завершения шага из файла, который пишет скрипт контейнера. Нет файла / мусор → None."""
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def _read(path: Path) -> str:
    # При таймауте контейнера финальный chmod не успевает отработать → логи остаются
    # root:640 (ловушка headless-1С). Диагностика не должна ронять весь прогон —
    # недоступный лог отдаём пустым (статус прогона и так будет no_result/таймаут).
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace") if path.exists() else ""
    except OSError:
        return ""


def compile_prefix(marker: str) -> str:
    name = f"ОбщийМодуль.{marker}" if marker == CAND_CONTEXT else marker
    return "{" + name + "("


def _parse_compile_log(
    text: str, candidate_marker: str = CAND_CONTEXT
) -> tuple[list[int], list[str]]:
    """Из лога /CheckModules → (строки ошибок модуля кандидата, тексты ошибок)."""
    lines, errors = [], []
    pattern = re.compile(
        re.escape(compile_prefix(candidate_marker)) + r"(\d+)(?:,\s*\d+)?\)\}\s*:?\s*(.*)"
    )
    for m in pattern.finditer(text or ""):
        lines.append(int(m.group(1)))
        errors.append(m.group(2).strip())
    return lines, errors


def parse_result(text: str, entry: str | None = None) -> OneCRunResult:
    """Разбор "PASSED=n;TOTAL=m;<лог>" + классификация платформенных ошибок (сигнал P)."""
    text = text.strip()
    m = RESULT_RE.search(text)
    if not m:
        # обработчик упал до тестов (КЛИЕНТ_ИСКЛЮЧЕНИЕ и т.п.)
        markers = [p for p in platform_error_markers() if p.lower() in text.lower()]
        return OneCRunResult(
            status="ok",
            passed=0,
            total=0,
            log=text[:LOG_LIMIT],
            platform_errors=markers,
            entry_point=entry,
        )
    log = m.group(3).strip()
    markers = [p for p in platform_error_markers() if p.lower() in log.lower()]
    faults, unverified = _count_verdicts(log)
    return OneCRunResult(
        status="ok",
        passed=int(m.group(1)),
        total=int(m.group(2)),
        log=log[:LOG_LIMIT],
        platform_errors=markers,
        platform_error_tests=faults,
        unverified_tests=unverified,
        entry_point=entry,
    )


def _count_platform_error_tests(log: str) -> int:
    """Сколько тестов упало платформенной ошибкой (сигнал P — clean/total).

    Лог формата «тестN ИСКЛЮЧЕНИЕ: …; тестM FAIL …»: режем по началам записей
    «тестN » и решаем по каждому сегменту (см. platform_fault). FAIL по значению (неверный
    ответ) платформенной ошибкой не считается — это территория оси M. Туда же уходит
    кривой текст запроса: он про авторство кода, а не про знание метаданных.

    Слово ИСКЛЮЧЕНИЕ при этом не требуется, и вот почему. Часть tasks/*/tests.bsl
    ловит исключение сама и пишет его текстом внутрь «тестN FAIL (…)». Балл P тогда
    зависел от того, как оформлен тест, а не от того, что сделала модель: на B5
    три теста упали на одной платформенной ошибке, а P выходил 3.3 вместо 0.
    Решает не слово ИСКЛЮЧЕНИЕ, а наличие маркера — простой FAIL его не содержит.
    """
    return _count_verdicts(log)[0]


def _count_verdicts(log: str) -> tuple[int, int]:
    """(тестов с провалом по метаданным, тестов без свидетельства) по логу прогона."""
    fault = unverified = 0
    for seg in re.split(r"(?=тест\d+\s)", log):
        if not re.match(r"тест\d+\s", seg):
            continue
        verdict = platform_verdict(seg)
        fault += verdict == "fault"
        unverified += verdict == "unverified"
    return fault, unverified


# ─────────────────────────────────────────────────────────────────────────────
# Форк-патч под Windows: нативный прогон B без Docker (PRISM_ONEC_RUNNER=win).
# Подменяем только обвязку исполнения/доступности; разбор вердиктов и кэш — те же.
# ─────────────────────────────────────────────────────────────────────────────

NATIVE_MODE = os.environ.get("PRISM_ONEC_RUNNER", "").strip().lower() in ("win", "native")
IS_WINDOWS_NATIVE = NATIVE_MODE

if NATIVE_MODE:
    from harness.execute.onec import runner_win as _native

    available = _native.available
    unavailable_reason = _native.unavailable_reason
    image_name = _native.image_name
    image_ref = _native.image_ref
    verify_platform = _native.verify_platform
    run_candidate = _native.run_candidate
    _empty_cfg_cache = _native._empty_cfg_cache
    _run_key = _native._run_key
