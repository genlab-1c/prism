"""Режимы исполнения кода кандидатов: local | docker.

Режим — ИНФРАСТРУКТУРА, не идентичность результата: баллы не зависят от способа
запуска (тот же OneScript), поэтому режим не входит в «версия × издание × конфиг»
и не живёт в editions/. Выбор — env PRISM_RUNNER (docker по умолчанию) или явно.

  docker — образ prism-onescript (docker/onescript.Dockerfile): без сети,
           лимиты CPU/память, код смонтирован read-only. ДЕФОЛТ: код LLM
           недоверенный, у OneScript есть доступ к ФС/сети — гоняем в песочнице.
  local  — oscript из tools/ прямо на хосте. Быстро; для своей разработки
           (явно: --runner local или PRISM_RUNNER=local).

Скореры не знают о режимах — зовут runner.run_os(file) и получают результат.
"""

from __future__ import annotations

import os
import re
import subprocess
import threading
from pathlib import Path

from pydantic import BaseModel

from harness import PRISM
from harness.execute import measure_cache
from harness.execute.docker import image_available, run_container
from harness.execute.environment import current

OSCRIPT = PRISM / "tools" / "onescript" / "bin" / "oscript"
DOCKER_IMAGE = "prism-onescript:2.0.1"
TIMEOUT_S = 15  # бюджет ПРОЦЕССОРНОГО времени (см. cpu_limit_s протокола)
# Сторож по настенным часам: во столько раз больше процессорного бюджета. Нужен только против
# зависаний (процесс, который ничего не считает, процессорное время не тратит). Его срабатывание
# означает «не измерено», а не «медленно»: под нагрузкой настенное время растягивается, и делать из
# него вердикт значит ставить балл в зависимость от того, чем ещё занята машина.
WALL_FACTOR = 5
# Среда .NET игнорирует мягкий сигнал об исчерпании процессорного времени и умирает лишь на
# жёстком лимите. Поэтому оболочку в контейнере НЕ заменяем через exec: она переживает дочерний
# процесс и сообщает отличимый код 152 вместо общего «убит» (137), который не отличить от
# нехватки памяти. Проверено: три прогона подряд дают 152, обычный скрипт по-прежнему даёт 0.
SIGXCPU_RC = 152  # 128 + 24: дочерний процесс исчерпал процессорный бюджет

# Лимиты docker-песочницы
SANDBOX_OPTS = ["--memory=256m", "--cpus=1", "--pids-limit=128"]


class ExecResult(BaseModel):
    """Итог запуска .os-файла."""

    stdout: str = ""
    stderr: str = ""
    rc: int | None = None  # None = таймаут
    timed_out: bool = False  # сторож по НАСТЕННЫМ часам: сбой окружения, «не измерено»
    cpu_exhausted: bool = False  # исчерпан бюджет ПРОЦЕССОРНОГО времени: свойство кода, не машины


def _cpu_limiter(cpu_seconds: int):
    """Ограничить ПРОЦЕССОРНОЕ время дочернего процесса.

    Мягкий лимит ниже жёсткого даёт отличимый код возврата 152 вместо общего «убит»: так
    «кандидат исчерпал бюджет» не путается с нехваткой памяти или падением окружения.
    """

    def apply() -> None:  # pragma: no cover — исполняется в дочернем процессе
        import resource

        resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 10))

    return apply


def _local_subprocess_kwargs(timeout: int) -> dict:
    """Доп. параметры запуска oscript (LocalRunner).

    На POSIX — процессорный лимит через preexec_fn (resource.setrlimit в дочернем
    процессе). На Windows preexec_fn и модуль resource недоступны — там тот же бюджет
    процессорного времени блюдёт _WindowsCpuWatchdog (GetProcessTimes).
    """
    if os.name == "posix":
        return {"preexec_fn": _cpu_limiter(timeout)}
    return {}


def _decode(raw: bytes | str | None) -> str:
    """Декодировать вывод движка в текст.

    oscript на Windows пишет в OEM-кодовой странице (на русской Windows это cp866), а не
    в UTF-8: при text=True это валило поток чтения (UnicodeDecodeError), и вывод терялся.
    Разбираем байты сами: сначала UTF-8 (POSIX), затем cp866/cp1251. Во всех кодовых
    страницах байты ASCII (включая маркеры PRISM_PASS/FAIL/ERR) совпадают, поэтому
    скоринг не зависит от выбранной страницы — меняется только читаемость текста ошибок.
    """
    if raw is None:
        return ""
    if isinstance(raw, str):
        return raw
    for enc in ("utf-8", "cp866", "cp1251"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


class _WindowsCpuWatchdog:
    """Windows-аналог POSIX RLIMIT_CPU для дочернего oscript.

    preexec_fn и resource.setrlimit на Windows недоступны, поэтому бюджет процессорного
    времени блюдёт поток-сторож: через GetProcessTimes он поллит накопленное время kernel+user
    и убивает процесс при превышении бюджета. Исчерпание бюджета — свойство КОДА (вечный цикл
    жжёт процессор), поэтому результат помечается cpu_exhausted, как на POSIX (код 152).
    Сторож по настенным часам остаётся отдельно (срабатывает на зависшее окружение, timed_out).
    """

    _POLL_S = 0.1

    def __init__(self, proc: subprocess.Popen, cpu_seconds: int):
        self._proc = proc
        self._budget = float(cpu_seconds)
        self._burned = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def burned_budget(self) -> bool:
        """Процесс убит сторожем за исчерпание процессорного бюджета."""
        return self._burned

    def start(self) -> None:
        self._thread = threading.Thread(target=self._watch, name="prism-cpu-watchdog", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)

    def _watch(self) -> None:  # pragma: no cover — Windows-only
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        open_proc = k32.OpenProcess
        open_proc.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        open_proc.restype = wintypes.HANDLE
        pid = getattr(self._proc, "pid", None)
        if not pid:
            return
        handle = open_proc(0x1000, False, pid)
        if not handle:
            return
        get_times = k32.GetProcessTimes
        get_times.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME),
        ]
        get_times.restype = wintypes.BOOL
        create = wintypes.FILETIME()
        exit_ = wintypes.FILETIME()
        kernel = wintypes.FILETIME()
        user = wintypes.FILETIME()
        try:
            while not self._stop.is_set():
                if not get_times(
                    handle,
                    ctypes.byref(create),
                    ctypes.byref(exit_),
                    ctypes.byref(kernel),
                    ctypes.byref(user),
                ):
                    return
                if self._cpu_seconds(kernel) + self._cpu_seconds(user) > self._budget:
                    self._burned = True
                    self._proc.kill()
                    return
                self._stop.wait(self._POLL_S)
        finally:
            k32.CloseHandle(handle)

    @staticmethod
    def _cpu_seconds(ft: wintypes.FILETIME) -> float:
        raw = (ft.dwHighDateTime << 32) | ft.dwLowDateTime
        return raw / 10_000_000.0


def _with_cpu_flag(proc) -> ExecResult:
    """Результат процесса с признаком «исчерпан процессорный бюджет»."""
    return ExecResult(
        stdout=_decode(proc.stdout),
        stderr=_decode(proc.stderr),
        rc=proc.returncode,
        # docker отдаёт 152 (оболочка сообщила о сигнале), локальный запуск — отрицательный
        # код сигнала: -24 если сигнал дошёл, -9 если среда его пережила до жёсткого лимита
        cpu_exhausted=proc.returncode in (SIGXCPU_RC, -24, -9),
    )


def _cache_key(kind: str, script: Path, tag: str, limit: int) -> str | None:
    """Ключ замера: ТЕКСТ скрипта, метка инструмента и БЮДЖЕТ процессорного времени.

    Скрипт собран харнессом из кода кандидата, скрытых тестов и логики сборки, поэтому
    изменение любой из частей меняет текст, а с ним и ключ — кэш инвалидируется сам.
    Бюджет в ключе обязателен: при другом лимите тот же скрипт даёт другой исход
    (уложился или исчерпал), и без него кэш вернул бы ответ от прежнего лимита.
    Не смогли прочитать файл — считаем без кэша (None).
    """
    try:
        text = script.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return measure_cache.key(kind, text, tag, str(limit))


class _OneScriptRunner(BaseModel):
    def run_os(self, script: Path, timeout: int = TIMEOUT_S) -> ExecResult:
        return self._run("run_os", script, timeout)

    def check_os(self, script: Path, timeout: int = TIMEOUT_S) -> ExecResult:
        """Компиляция без исполнения для оси S."""
        return self._run("check_os", script, timeout)

    def run_os_codestat(
        self, script: Path, stat_path: Path, timeout: int = TIMEOUT_S
    ) -> ExecResult:
        return self._run("codestat", script, timeout, stat_path)

    def _run(
        self, kind: str, script: Path, timeout: int, stat_path: Path | None = None
    ) -> ExecResult:
        if stat_path is not None:
            if stat_path.resolve() == script.resolve():
                raise ValueError("Пути исходника и отчёта должны различаться")
            stat_path.parent.mkdir(parents=True, exist_ok=True)
            stat_path.unlink(missing_ok=True)
        key = _cache_key(kind, script, self.tag, timeout)
        hit = measure_cache.get(key) if key else None
        if hit is not None and (stat_path is None or hit.get("_stat")):
            if stat_path is not None:
                stat_path.write_text(hit["_stat"], encoding="utf-8")
            return ExecResult(**hit)
        try:
            proc = self._invoke(script, timeout, kind == "check_os", stat_path)
        except subprocess.TimeoutExpired:
            return ExecResult(timed_out=True)
        result = _with_cpu_flag(proc)
        # Коды самого docker run не описывают работу скрипта.
        if self.name == "docker" and result.rc in (125, 126, 127):
            return result
        if key:
            data = result.model_dump()
            if stat_path is not None:
                stat = _read_text(stat_path)
                if not stat:
                    return result
                data["_stat"] = stat
            measure_cache.put(key, data)
        return result


def _oscript_executable() -> Path:
    """Бинарь oscript: на Windows рядом лежит oscript.exe, а не POSIX-обёртка."""
    if os.name == "nt":
        exe = OSCRIPT.with_name("oscript.exe")
        if exe.exists():
            return exe
    return OSCRIPT


class LocalRunner(_OneScriptRunner):
    """oscript на хосте (tools/get-onescript.sh)."""

    name: str = "local"

    @property
    def tag(self) -> str:
        """Метка версии инструмента для ключа кэша: путь и размер бинаря oscript."""
        try:
            binary = _oscript_executable()
            return f"local:{binary}:{binary.stat().st_size}"
        except OSError:
            return "local:?"

    def available(self) -> bool:
        return _oscript_executable().exists()

    def unavailable_reason(self) -> str:
        return "oscript не установлен — ./tools/get-onescript.sh"

    def _invoke(self, script, timeout, check, stat_path):
        flags = ["-check"] if check else []
        if stat_path is not None:
            flags.append(f"-codestat={stat_path}")
        cmd = [str(_oscript_executable()), *flags, str(script)]
        if os.name != "nt":
            return subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout * WALL_FACTOR,
                **_local_subprocess_kwargs(timeout),
            )
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        watchdog = _WindowsCpuWatchdog(proc, timeout)
        watchdog.start()
        try:
            stdout, stderr = proc.communicate(timeout=timeout * WALL_FACTOR)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise
        finally:
            watchdog.stop()
        rc = -9 if watchdog.burned_budget else proc.returncode
        return subprocess.CompletedProcess(cmd, rc, _decode(stdout), _decode(stderr))


class DockerRunner(_OneScriptRunner):
    """oscript в песочнице: без сети, лимиты, read-only монтирование кода."""

    name: str = "docker"
    image: str = DOCKER_IMAGE

    @property
    def tag(self) -> str:
        """Метка версии инструмента для ключа кэша: тег образа."""
        return self.image

    def available(self) -> bool:
        return image_available(self.image)

    def unavailable_reason(self) -> str:
        return (
            f"нет docker-образа {self.image} — "
            f"docker build -t {self.image} -f docker/onescript.Dockerfile ."
        )

    def _invoke(self, script, timeout, check, stat_path):
        script = script.resolve()
        mounts = ["-v", f"{script.parent}:/sandbox:ro"]
        flags = ["-check"] if check else []
        if stat_path is not None:
            stat_path = stat_path.resolve()
            mounts.extend(["-v", f"{stat_path.parent}:/out"])
            flags.append(f"-codestat=/out/{stat_path.name}")
        # Пути передаются аргументами, в том числе если имя содержит пробелы.
        return run_container(
            [
                *SANDBOX_OPTS,
                "--user",
                f"{getattr(os, 'getuid', lambda: 0)()}:{getattr(os, 'getgid', lambda: 0)()}",
                *mounts,
                self.image,
                "sh",
                "-c",
                'ulimit -S -t "$1"; ulimit -H -t "$2"; shift 2; oscript "$@"',
                "prism-os",
                str(timeout),
                str(timeout + 10),
                *flags,
                f"/sandbox/{script.name}",
            ],
            prefix="os",
            timeout=timeout * WALL_FACTOR + 10,
        )


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


Runner = LocalRunner | DockerRunner


def for_profile(runner, version: str):
    """Docker выбираем по версии. Уже установленный локальный OneScript сверяем."""
    if isinstance(runner, DockerRunner):
        return runner.model_copy(update={"image": f"prism-onescript:{version}"})
    if isinstance(runner, LocalRunner) and runner.available():
        try:
            result = subprocess.run(
                [str(_oscript_executable()), "--version"],
                text=True,
                capture_output=True,
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError("Не удалось проверить версию OneScript") from exc
        if result.returncode or not re.search(
            r"(?<![\d.])" + re.escape(version) + r"(?!\d)", result.stdout
        ):
            raise ValueError(f"Требуется OneScript {version}, получено {result.stdout.strip()!r}")
    return runner


def get_runner(mode: str | None = None) -> Runner:
    """Фабрика по режиму: аргумент → env PRISM_RUNNER → docker (песочница по умолчанию)."""
    mode = (mode or os.environ.get("PRISM_RUNNER") or "docker").lower()
    runtime = current()
    tool = runtime.profile.tools.onescript if runtime else None
    if mode == "local":
        return for_profile(LocalRunner(), tool.version) if tool else LocalRunner()
    if mode == "docker":
        return for_profile(DockerRunner(), tool.version) if tool else DockerRunner()
    raise ValueError(f"неизвестный режим исполнения: {mode!r} (local | docker)")
