"""Нативный раннер категории B: реальная 1С на хосте Windows (без Docker).

Включается переменной PRISM_ONEC_RUNNER=win|native (см. патч в конце runner.py).
Docker-путь апстрима остаётся поведением по умолчанию. Раннер повторяет ту же
последовательность шагов, что и контейнер: CREATEINFOBASE → LoadConfigFromFiles →
UpdateDBCfg → CheckModules → ENTERPRISE /C ПрогонТеста, и возвращает тот же
OneCRunResult (включая поля осей S/M/O/P, кэш и техжурнал).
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

from harness import PRISM
from harness.bank.task_yaml import read_task_yaml
from harness.execute import measure_cache
from harness.execute.environment import current
from harness.execute.onec.assemble import CAND_CONTEXT, assemble_run_config, module_marker
from harness.execute.onec.cache import assembly_inputs
from harness.execute.onec.lock_trace import lock_before_balance_read
from harness.execute.onec.techlog import database_evidence
from harness.utils.bsl import select_entry_point

RUN_CACHE_VERSION = "win4"

DOS_83 = r"C:\tools\1cv8\8.3.27.2342\Program Files 64\1cv8\8.3.27.2342\bin\1cv8.exe"
DOS_83_PF = r"C:\Program Files\1cv8\8.3.27.2490\bin\1cv8.exe"
DOS_85 = r"C:\Program Files\1cv8\8.5.4.2072\bin\1cv8.exe"

STEP_TIMEOUT_S = int(os.environ.get("PRISM_ONEC_STEP_TIMEOUT_S", "240"))
ENTERPRISE_TIMEOUT_S = int(os.environ.get("PRISM_ONEC_RUN_TIMEOUT_S", "120"))
PERF_ENTERPRISE_TIMEOUT_S = int(os.environ.get("PRISM_ONEC_PERF_TIMEOUT_S", "240"))

_TL_LOCK = threading.Lock()
_empty_cfg_lock = threading.Lock()

SUB_RE = re.compile(
    r"^\s*(?:Функция|Процедура|Function|Procedure)\s+([\wа-яА-ЯёЁ]+)\s*\(",
    re.MULTILINE | re.IGNORECASE,
)


def _platform(profile=None):
    if profile is not None:
        return getattr(profile, "platform", None)
    runtime = current()
    return runtime.profile.platform if runtime else None


def _candidate_paths(platform) -> list[str]:
    env_bin = (os.environ.get("PRISM_ONEC_BIN") or "").strip()
    out: list[str] = []
    if env_bin:
        out.append(env_bin)
    if platform is not None and str(platform.version).startswith("8.5"):
        out.append(DOS_85)
        for found in sorted(Path(r"C:\Program Files\1cv8").glob("8.5.*/bin/1cv8.exe")):
            out.append(str(found))
    else:
        out.extend([DOS_83, DOS_83_PF])
        root = Path(r"C:\Program Files\1cv8")
        if root.is_dir():
            for found in sorted(root.glob("8.3.*/bin/1cv8.exe")):
                out.append(str(found))
    return out


def native_bin(profile=None) -> Path:
    """Бинарь 1С под профиль окружения: 8.3.27 или 8.5.4 (PRISM_ONEC_BIN — приоритет)."""
    platform = _platform(profile)
    candidates = _candidate_paths(platform)
    for value in candidates:
        path = Path(value)
        if path.is_file():
            return path
    return Path(candidates[0] if candidates else DOS_83)


def onec_bin(profile=None) -> str:
    return str(native_bin(profile))


def _build_from_path(path: str | Path) -> str | None:
    match = re.search(r"(\d+\.\d+\.\d+\.\d+)", str(path))
    return match.group(1) if match else None


@lru_cache(maxsize=16)
def _platform_tag_for(path: str) -> str:
    return f"native-win:{_build_from_path(path) or 'unknown'}"


def platform_tag(profile=None) -> str:
    return _platform_tag_for(str(native_bin(profile).resolve()))


def available() -> bool:
    return native_bin().is_file()


def unavailable_reason() -> str:
    return f"нет нативной 1С ({native_bin()}) — задайте PRISM_ONEC_BIN"


def image_name(profile=None) -> str:
    return platform_tag(profile)


def image_ref() -> str:
    return platform_tag()


def verify_platform(profile) -> dict:
    """Проверить локальную сборку 1С; patch-версия native допускается в рамках family."""
    platform = profile.platform
    path = native_bin(profile)
    if not path.is_file():
        raise ValueError(f"{profile.id}: нет нативной 1С ({path})")
    actual = _build_from_path(path)
    if not actual or not actual.startswith(platform.version + "."):
        raise ValueError(
            f"{profile.id}: требуется 1С {platform.build or platform.version}, обнаружена {actual}"
        )
    # Для нативного режима на этой машине допустима другая patch-сборка той же версии
    # (например 8.3.27.2342 вместо 8.3.27.1508); реальная сборка входит в тег кэша.
    return dict(profile=profile.id, platform_version=platform.version, build=actual,
                image_id=platform_tag(profile))


def _kill_tree(pid: int) -> None:
    try:
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass


def _run_onec(
    args: list[str], timeout: int, out_file: Path | None = None, profile=None
) -> tuple[int | None, bool]:
    cmd = [onec_bin(profile), *[str(a) for a in args]]
    if out_file is not None:
        cmd += ["/Out", str(out_file)]
    verbose = os.environ.get("PRISM_ONEC_VERBOSE") == "1"
    if verbose:
        print("[onec-win] " + " ".join(cmd), file=sys.stderr, flush=True)
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return None, False
    try:
        code = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(proc.pid)
        time.sleep(1.0)
        return None, True
    return code, False


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace") if path.exists() else ""
    except OSError:
        return ""


def _ib_conn(ib_dir: Path) -> str:
    return f"File={ib_dir};Locale=ru_RU;"


def _clean(work_dir: Path) -> None:
    for name in ("ib", "techlog"):
        target = work_dir / name
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
    for name in (
        "result.txt", "check.log", "check.rc", "enterprise.rc", "load.log", "upd.log",
        "create.log", "ent.log", "perf_steps.txt", "logcfg.xml",
    ):
        target = work_dir / name
        if target.exists():
            try:
                target.unlink()
            except OSError:
                pass
    (work_dir / "techlog").mkdir(parents=True, exist_ok=True)


def _empty_cfg_cache() -> Path | None:
    tag = platform_tag().replace(":", "-")
    cache_root = PRISM / "work" / "_onec" / tag
    cache = cache_root / "empty-cfg"
    if (cache / "Configuration.xml").exists():
        return cache
    with _empty_cfg_lock:
        if (cache / "Configuration.xml").exists():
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
            ["DESIGNER", "/IBConnectionString", _ib_conn(ib0),
             "/DumpConfigToFiles", cache, "/Quit"],
            STEP_TIMEOUT_S * 2,
            cache_root / "dump.log",
        )
        return cache if (cache / "Configuration.xml").exists() and not timed_out else None


def _tl_conf_dirs() -> list[Path]:
    bin_dir = Path(onec_bin()).parent
    dirs = [bin_dir / "conf"]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        dirs.append(Path(local) / "1C" / "1cv8" / "conf")
    dirs.append(
        Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "1C" / "1cv8" / "conf"
    )
    return dirs


def _writable_dir(path: Path) -> bool:
    try:
        if not path.is_dir():
            return False
        probe = path / f".prism_write_{os.getpid()}"
        probe.write_bytes(b"")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def _tl_conf_dir() -> Path | None:
    dirs = _tl_conf_dirs()
    for cand in dirs:
        if _writable_dir(cand):
            return cand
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


def _run_logcfg(work_dir: Path, lock_check: bool = False) -> str:
    from harness.execute.onec import runner as onec

    base = onec.RUN_LOGCFG_LOCK if lock_check else onec.RUN_LOGCFG
    location = str(work_dir / "techlog")
    return re.sub(
        r'location="[^"]*"', lambda m: f'location="{location}"', base, count=1
    )


def _tech_log_session(
    work_dir: Path, run: callable, cfg_text: str | None = None
) -> tuple[int | None, bool]:
    cfg_dir = _tl_conf_dir()
    if cfg_dir is None:
        return run(), False
    cfg_path = cfg_dir / "logcfg.xml"
    if cfg_text is None:
        cfg_text = _run_logcfg(work_dir)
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


def _kill_stale_1cv8(work_dir: Path) -> int:
    """Убить зависшие 1cv8 только ЭТОГО прогона (не трогая параллельные задачи)."""
    marker = str(work_dir).replace("'", "''")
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


def _startup_cleanup(work_dir: Path) -> str | None:
    killed = _kill_stale_1cv8(work_dir)
    dropped = _drop_stale_logcfg() if not _TL_LOCK.locked() else False
    if not killed and not dropped:
        return None
    return (
        f"зачистка хвостов прогона: осиротевших 1cv8={killed}"
        + (", stale logcfg.xml снят (копия в work/)" if dropped else "")
    )


def detect_entry_point(code: str, patterns: list[str], *, document: bool = False) -> str | None:
    return select_entry_point(SUB_RE.findall(code), patterns, fallback=not document)


def _run_key(candidate_code: str, task_dir: Path, entry: str | None) -> str | None:
    try:
        parts = [RUN_CACHE_VERSION, candidate_code, entry or "", platform_tag()]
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


def run_candidate(
    candidate_code: str, task_dir: Path, work_dir: Path, entry_patterns: list[str]
) -> "OneCRunResult":  # noqa: F821 - тип из runner
    from harness.execute.onec import runner as onec

    task_meta = read_task_yaml(task_dir / "task.yaml")
    object_document = task_meta.get("candidate_object_document")
    entry = detect_entry_point(candidate_code, entry_patterns, document=bool(object_document))
    lock_check = bool(task_meta.get("lock_order_check"))
    candidate_marker = module_marker(object_document)
    work_dir.mkdir(parents=True, exist_ok=True)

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
        out = onec._verdict(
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

    empty_cfg = work_dir / "empty-cfg"
    if not (empty_cfg / "Configuration.xml").exists():
        cache = _empty_cfg_cache()
        if cache is None:
            return onec.OneCRunResult(
                status="infra_error",
                entry_point=entry,
                infra_detail="не удалось выгрузить пустую конфигурацию (кэш)",
            )
        shutil.copytree(cache, empty_cfg, dirs_exist_ok=True)

    assemble_run_config(
        task_dir,
        candidate_code,
        entry or onec.ENTRY_PLACEHOLDER,
        empty_cfg,
        work_dir / "run-cfg",
        result_path=str(work_dir / "result.txt"),
    )
    cleanup_note = _startup_cleanup(work_dir)
    _clean(work_dir)
    conn = _ib_conn(work_dir / "ib")
    timed_out = False
    steps: list[str] = []

    def note(label: str, code: int | None, timeout_hit: bool) -> None:
        steps.append(f"{label}={'timeout' if timeout_hit else code}")

    code, t1 = _run_onec(["CREATEINFOBASE", conn], STEP_TIMEOUT_S, work_dir / "create.log")
    note("create", code, t1)
    timed_out |= t1
    if not (work_dir / "ib").exists():
        return onec.OneCRunResult(
            status="infra_error",
            entry_point=entry,
            infra_detail=(
                f"CREATEINFOBASE не создал базу ({'; '.join(steps)}); "
                f"create.log: {_read(work_dir / 'create.log')[:300]}"
            ),
        )

    code, t2 = _run_onec(
        ["DESIGNER", "/IBConnectionString", conn, "/LoadConfigFromFiles",
         work_dir / "run-cfg", "/Quit"],
        STEP_TIMEOUT_S,
        work_dir / "load.log",
    )
    note("load", code, t2)
    timed_out |= t2

    code, t3 = _run_onec(
        ["DESIGNER", "/IBConnectionString", conn, "/UpdateDBCfg", "/Quit"],
        STEP_TIMEOUT_S,
        work_dir / "upd.log",
    )
    note("update", code, t3)
    timed_out |= t3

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

    lines, _ = onec._parse_compile_log(_read(work_dir / "check.log"), candidate_marker)
    if entry is not None and not lines and check_code in (0, None):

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

        _, tl_on = _tech_log_session(
            work_dir, launch, cfg_text=_run_logcfg(work_dir, lock_check)
        )
        if not tl_on:
            note("techlog", "off", False)
        time.sleep(1.0)

    touched, written = database_evidence(work_dir, candidate_marker)
    res = onec._verdict(
        work_dir,
        entry,
        timed_out,
        db_touched=touched,
        candidate_marker=candidate_marker,
    )
    res.db_write_observed = written
    res.lock_check_required = lock_check
    if lock_check and res.status == "ok":
        res.lock_before_read = lock_before_balance_read(work_dir, candidate_marker)
    if steps:
        res.infra_detail = (res.infra_detail + " | " if res.infra_detail else "") + ", ".join(steps)
    if cleanup_note:
        res.infra_detail = (res.infra_detail + " | " if res.infra_detail else "") + cleanup_note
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
        measure_cache.put(
            ckey,
            {
                "check": _read(work_dir / "check.log"),
                "result": _read(work_dir / "result.txt"),
                "load": _read(work_dir / "load.log")[:2000],
                "check_rc": _read(work_dir / "check.rc"),
                "ent_rc": _read(work_dir / "enterprise.rc"),
                "db": res.db_touched,
                "sdbl_write_v1": res.db_write_observed,
                "lock_before_read": res.lock_before_read,
            },
        )
    return res


def _perf_logcfg(work_dir: Path) -> str | None:
    try:
        text = (work_dir / "logcfg.xml").read_text(encoding="utf-8-sig")
    except OSError:
        return None
    location = str(work_dir / "techlog")
    return re.sub(r'location="[^"]*"', lambda m: f'location="{location}"', text, count=1)


def perf_container(work_dir: Path) -> None:
    """Нативный аналог контейнерного скрипта замера O (perf_run._run_container)."""
    for name in ("ib", "techlog"):
        target = work_dir / name
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
    for name in ("result.txt", "ent.log", "load.log", "upd.log", "create.log", "perf_steps.txt"):
        target = work_dir / name
        if target.exists():
            try:
                target.unlink()
            except OSError:
                pass
    (work_dir / "techlog").mkdir(parents=True, exist_ok=True)
    conn = _ib_conn(work_dir / "ib")
    steps: list[str] = []
    code, timed_out = _run_onec(
        ["CREATEINFOBASE", conn], STEP_TIMEOUT_S, work_dir / "create.log"
    )
    steps.append(f"create={'timeout' if timed_out else code}")
    if not (work_dir / "ib").exists():
        (work_dir / "perf_steps.txt").write_text("; ".join(steps), encoding="utf-8")
        return
    code, timed_out = _run_onec(
        ["DESIGNER", "/IBConnectionString", conn, "/LoadConfigFromFiles",
         work_dir / "run-cfg", "/Quit"],
        STEP_TIMEOUT_S,
        work_dir / "load.log",
    )
    steps.append(f"load={'timeout' if timed_out else code}")
    code, timed_out = _run_onec(
        ["DESIGNER", "/IBConnectionString", conn, "/UpdateDBCfg", "/Quit"],
        STEP_TIMEOUT_S,
        work_dir / "upd.log",
    )
    steps.append(f"update={'timeout' if timed_out else code}")

    def launch() -> int | None:
        code, timed_out = _run_onec(
            ["ENTERPRISE", "/IBConnectionString", conn, "/C", "ПрогонТеста"],
            PERF_ENTERPRISE_TIMEOUT_S,
            work_dir / "ent.log",
        )
        steps.append(f"enterprise={'timeout' if timed_out else code}")
        return code

    _, tl_on = _tech_log_session(work_dir, launch, cfg_text=_perf_logcfg(work_dir))
    steps.append("techlog=on" if tl_on else "techlog=off")
    time.sleep(2.0)
    (work_dir / "perf_steps.txt").write_text("; ".join(steps), encoding="utf-8")
