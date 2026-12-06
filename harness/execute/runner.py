"""Режимы исполнения кода кандидатов: local | docker.

Режим — ИНФРАСТРУКТУРА, не идентичность результата: баллы не зависят от способа
запуска (тот же OneScript), поэтому режим не входит в «версия × издание × конфиг»
и не живёт в editions/. Выбор — env PRISM_RUNNER (docker по умолчанию) или явно.

  docker — образ prism-onescript (docker/onescript.Dockerfile): без сети,
           лимиты CPU/память, код смонтирован read-only. ДЕФОЛТ: код LLM
           недоверенный, у OneScript есть доступ к ФС/сети — гоняем в песочнице.
  local  — oscript из tools/ прямо на хосте. Быстро; для своей разработки
           (явно: --runner local или PRISM_RUNNER=local). На Windows это единственный
           доступный режим: docker-песочница требует Linux-контейнеров.

Скореры не знают о режимах — зовут runner.run_os(file) и получают результат.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import uuid
from pathlib import Path

from pydantic import BaseModel

from harness.execute import measure_cache
from harness.loaders import PRISM

IS_WINDOWS = os.name == "nt"
# На Windows движок называется oscript.exe: без расширения exists() не находит файл,
# available() отвечает False, а метка инструмента в артефактах выходит "local:?".
OSCRIPT = PRISM / "tools" / "onescript" / "bin" / ("oscript.exe" if IS_WINDOWS else "oscript")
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
SANDBOX_OPTS = ["--network=none", "--memory=256m", "--cpus=1", "--pids-limit=128"]


class ExecResult(BaseModel):
    """Итог запуска .os-файла."""

    stdout: str = ""
    stderr: str = ""
    rc: int | None = None  # None = таймаут
    timed_out: bool = False  # сторож по НАСТЕННЫМ часам: сбой окружения, «не измерено»
    cpu_exhausted: bool = False  # исчерпан бюджет ПРОЦЕССОРНОГО времени: свойство кода, не машины
    cpu_used_s: float | None = None  # сколько процессорного времени потратил процесс (Windows)


def _cpu_limiter(cpu_seconds: int):
    """Ограничить ПРОЦЕССОРНОЕ время дочернего процесса.

    Мягкий лимит ниже жёсткого даёт отличимый код возврата 152 вместо общего «убит»: так
    «кандидат исчерпал бюджет» не путается с нехваткой памяти или падением окружения.
    """

    def apply() -> None:  # pragma: no cover — исполняется в дочернем процессе
        import resource

        resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 10))

    return apply


def _with_cpu_flag(proc) -> ExecResult:
    """Результат процесса с признаком «исчерпан процессорный бюджет»."""
    return ExecResult(
        stdout=proc.stdout,
        stderr=proc.stderr,
        rc=proc.returncode,
        # docker отдаёт 152 (оболочка сообщила о сигнале), локальный запуск — отрицательный
        # код сигнала: -24 если сигнал дошёл, -9 если среда его пережила до жёсткого лимита
        cpu_exhausted=proc.returncode in (SIGXCPU_RC, -24, -9),
    )


class _FILETIME(ctypes.Structure):  # noqa: N801 — имя поля Win32-API
    _fields_ = [("low", ctypes.c_uint32), ("high", ctypes.c_uint32)]


_KERNEL32 = None  # лениво: windll доступен только на Windows


def _kernel32():
    """kernel32 с объявленными сигнатурами.

    Без argtypes/restype ctypes возвращает int и обрезает 64-битные дескрипторы, а указатели
    на структуры не принимает — вызовы падают с «cannot be converted to pointer».
    """
    global _KERNEL32
    if _KERNEL32 is None:
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.GetCurrentProcess.argtypes = []
        k.DuplicateHandle.restype = ctypes.c_bool
        k.DuplicateHandle.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.c_uint32,
            ctypes.c_bool,
            ctypes.c_uint32,
        ]
        k.GetProcessTimes.restype = ctypes.c_bool
        k.GetProcessTimes.argtypes = [ctypes.c_void_p] + [ctypes.POINTER(_FILETIME)] * 4
        k.CloseHandle.restype = ctypes.c_bool
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        _KERNEL32 = k
    return _KERNEL32


def _win_open_witness(proc) -> "ctypes.c_void_p | None":
    """Дублируем дескриптор процесса до того, как Popen его закроет.

    Popen закрывает свой _handle, едва узнав код возврата, а процессорное время процесса
    читается только по живому дескриптору. Дубликат держим сами и закрываем сами.
    """
    handle = getattr(proc, "_handle", None)
    if handle is None:
        return None
    dup = ctypes.c_void_p()
    own = _kernel32().GetCurrentProcess()
    if not _kernel32().DuplicateHandle(
        own, ctypes.c_void_p(int(handle)), own, ctypes.byref(dup), 0, False, 0x2
    ):  # 0x2 = DUPLICATE_SAME_ACCESS
        return None
    return dup


def _win_cpu_used(dup: "ctypes.c_void_p | None") -> float | None:
    """Суммарное процессорное время процесса (ядро + пользователь), секунды; None — не удалось."""
    if dup is None:
        return None

    def as_seconds(ft: _FILETIME) -> float:
        return ((ft.high << 32) | ft.low) / 1e7  # FILETIME — в интервалах по 100 нс

    creation, exit_, kernel, user = _FILETIME(), _FILETIME(), _FILETIME(), _FILETIME()
    ok = _kernel32().GetProcessTimes(
        dup, ctypes.byref(creation), ctypes.byref(exit_), ctypes.byref(kernel), ctypes.byref(user)
    )
    _kernel32().CloseHandle(dup)
    if not ok:
        return None
    return as_seconds(kernel) + as_seconds(user)


def _spawn_oscript(argv: list[str], wall_timeout: int, cpu_seconds: int) -> ExecResult:
    """Запуск oscript: бюджет ПРОЦЕССОРНОГО времени плюс сторож по настенным часам.

    POSIX: мягкий/жёсткий RLIMIT_CPU — код 152/-24/-9 отличает «исчерпал бюджет» от «убит».
    Windows: preexec_fn не поддерживается, поэтому бюджет восстанавливается постфактум по
    накопленному процессорному времени процесса. Без этого превышение бюджета выглядело бы
    как сработка настенного сторожа, то есть как «не измерено», а не как вина кандидата.
    """
    kwargs: dict = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE, "text": True}
    if IS_WINDOWS:
        # Движок печатает в кодовой странице консоли (CP866): без явной UTF-8 дешифровки
        # текстовый режим даёт битые байты, а reader-поток падает и stdout становится None.
        kwargs["encoding"] = "utf-8"
        kwargs["errors"] = "replace"
    else:
        kwargs["preexec_fn"] = _cpu_limiter(cpu_seconds)
    proc = subprocess.Popen(argv, **kwargs)
    witness = _win_open_witness(proc) if IS_WINDOWS else None
    timed_out = False
    try:
        out, err = proc.communicate(timeout=wall_timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        proc.kill()
        out, err = proc.communicate()
    used = _win_cpu_used(witness)
    res = ExecResult(
        stdout=out or "",
        stderr=err or "",
        rc=proc.returncode,
        cpu_exhausted=proc.returncode in (SIGXCPU_RC, -24, -9),
        cpu_used_s=round(used, 2) if used is not None else None,
    )
    if used is not None and used >= cpu_seconds:
        # Кандидат потратил больше процессорного бюджета, чем положено, — это свойство кода,
        # и оно важнее того, успел ли его убить настенный сторож.
        res.cpu_exhausted = True
        res.timed_out = False
    elif timed_out:
        res.timed_out = True
    return res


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


def _oscript_argv(script: Path, *flags: str) -> list[str]:
    """Команда движка: движок, флаги, файл.

    На Windows флаг кодировки обязателен и обязан стоять ДО остальных флагов: oscript считает
    первым файлом любой аргумент после -check, поэтому '-check -encoding=utf-8 file' читает
    '-encoding=utf-8' как исходник. Без флага движок печатает в кодовой странице консоли.
    """
    argv = [str(OSCRIPT)]
    if IS_WINDOWS:
        argv.append("-encoding=utf-8")
    argv.extend(flags)
    argv.append(str(script))
    return argv


class LocalRunner(BaseModel):
    """oscript на хосте (tools/get-onescript.sh)."""

    name: str = "local"

    @property
    def tag(self) -> str:
        """Метка версии инструмента для ключа кэша: путь и размер бинаря oscript."""
        try:
            return f"local:{OSCRIPT}:{OSCRIPT.stat().st_size}"
        except OSError:
            return "local:?"

    def available(self) -> bool:
        return OSCRIPT.exists()

    def unavailable_reason(self) -> str:
        if IS_WINDOWS:
            return (
                f"oscript не найден: {OSCRIPT} — скачайте OneScript win-x64 и распакуйте в tools/onescript"
            )
        return "oscript не установлен — ./tools/get-onescript.sh"

    def run_os(self, script: Path, timeout: int = TIMEOUT_S) -> ExecResult:
        k = _cache_key("run_os", script, self.tag, timeout)
        hit = measure_cache.get(k) if k else None
        if hit is not None:
            return ExecResult(**hit)
        res = _spawn_oscript(_oscript_argv(script), timeout * WALL_FACTOR, timeout)
        if res.timed_out:
            return res  # сторож по часам: свойство машины, не кэшируем
        if k:
            measure_cache.put(k, res.model_dump())
        return res

    def check_os(self, script: Path, timeout: int = TIMEOUT_S) -> ExecResult:
        """Только разбор и компиляция, без исполнения (`oscript -check`) — вердикт оси S."""
        k = _cache_key("check_os", script, self.tag, timeout)
        hit = measure_cache.get(k) if k else None
        if hit is not None:
            return ExecResult(**hit)
        res = _spawn_oscript(_oscript_argv(script, "-check"), timeout * WALL_FACTOR, timeout)
        if res.timed_out:
            return res
        if k:
            measure_cache.put(k, res.model_dump())
        return res

    def run_os_codestat(
        self, script: Path, stat_path: Path, timeout: int = TIMEOUT_S
    ) -> ExecResult:
        """Как run_os, но с -codestat: oscript пишет в stat_path счётчик строк (ось O-исп.)."""
        k = _cache_key("codestat", script, self.tag, timeout)
        hit = measure_cache.get(k) if k else None
        if hit is not None:  # вместе с выводом восстанавливаем и файл счётчиков
            stat_path.parent.mkdir(parents=True, exist_ok=True)
            stat_path.write_text(hit.pop("_stat", ""), encoding="utf-8")
            return ExecResult(**hit)
        res = _spawn_oscript(
            _oscript_argv(script, f"-codestat={stat_path}"), timeout * WALL_FACTOR, timeout
        )
        if res.timed_out:
            return res
        if k:
            measure_cache.put(k, {**res.model_dump(), "_stat": _read_text(stat_path)})
        return res


class DockerRunner(BaseModel):
    """oscript в песочнице: без сети, лимиты, read-only монтирование кода."""

    name: str = "docker"
    image: str = DOCKER_IMAGE

    @property
    def tag(self) -> str:
        """Метка версии инструмента для ключа кэша: тег образа."""
        return self.image

    def available(self) -> bool:
        try:
            return (
                subprocess.run(
                    ["docker", "image", "inspect", self.image], capture_output=True, timeout=10
                ).returncode
                == 0
            )
        except (subprocess.TimeoutExpired, FileNotFoundError):
            return False

    def unavailable_reason(self) -> str:
        if IS_WINDOWS:
            return (
                f"нет docker-образа {self.image}; на Windows песочница требует Linux-контейнеров — "
                f"используйте --runner local (PRISM_RUNNER=local)"
            )
        return (
            f"нет docker-образа {self.image} — "
            f"docker build -t {self.image} -f docker/onescript.Dockerfile ."
        )

    def run_os(self, script: Path, timeout: int = TIMEOUT_S) -> ExecResult:
        script = script.resolve()
        k = _cache_key("run_os", script, self.tag, timeout)
        hit = measure_cache.get(k) if k else None
        if hit is not None:
            return ExecResult(**hit)
        container = f"prism-os-{uuid.uuid4().hex[:12]}"
        # --user uid хоста: иначе контейнерный пользователь не прочитает каталоги 0700
        # (например, pytest tmp_path); непривилегированность сохраняется
        cmd = [
            "docker",
            "run",
            "--rm",
            "--name",
            container,
            *SANDBOX_OPTS,
            "--user",
            f"{os.getuid()}:{os.getgid()}",
            "-v",
            f"{script.parent}:/sandbox:ro",
            self.image,
            "sh",
            "-c",
            f"ulimit -S -t {timeout}; ulimit -H -t {timeout + 10}; oscript /sandbox/{script.name}",
        ]
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, timeout=timeout * WALL_FACTOR + 10
            )  # сторож по часам с запасом на старт контейнера
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "rm", "-f", container], capture_output=True)
            return ExecResult(timed_out=True)  # сторож по часам — свойство машины, не входа
        res = _with_cpu_flag(proc)
        if k:
            measure_cache.put(k, res.model_dump())
        return res

    def check_os(self, script: Path, timeout: int = TIMEOUT_S) -> ExecResult:
        """Только разбор и компиляция, без исполнения (`oscript -check`) — вердикт оси S."""
        script = script.resolve()
        k = _cache_key("check_os", script, self.tag, timeout)
        hit = measure_cache.get(k) if k else None
        if hit is not None:
            return ExecResult(**hit)
        container = f"prism-os-{uuid.uuid4().hex[:12]}"
        cmd = [
            "docker",
            "run",
            "--rm",
            "--name",
            container,
            *SANDBOX_OPTS,
            "--user",
            f"{os.getuid()}:{os.getgid()}",
            "-v",
            f"{script.parent}:/sandbox:ro",
            self.image,
            "sh",
            "-c",
            f"ulimit -S -t {timeout}; ulimit -H -t {timeout + 10}; "
            f"oscript -check /sandbox/{script.name}",
        ]
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, timeout=timeout * WALL_FACTOR + 10
            )
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "rm", "-f", container], capture_output=True)
            return ExecResult(timed_out=True)
        res = _with_cpu_flag(proc)
        if k:
            measure_cache.put(k, res.model_dump())
        return res

    def run_os_codestat(
        self, script: Path, stat_path: Path, timeout: int = TIMEOUT_S
    ) -> ExecResult:
        """Как run_os, но с -codestat. Код смонтирован ro (/sandbox), отчёт пишется в
        rw-каталог /out — чтобы недоверенный кандидат не писал в каталог с кодом."""
        k = _cache_key("codestat", script, self.tag, timeout)
        hit = measure_cache.get(k) if k else None
        if hit is not None:  # вместе с выводом восстанавливаем и файл счётчиков
            stat_path.parent.mkdir(parents=True, exist_ok=True)
            stat_path.write_text(hit.pop("_stat", ""), encoding="utf-8")
            return ExecResult(**hit)
        script, stat_path = script.resolve(), stat_path.resolve()
        stat_path.parent.mkdir(parents=True, exist_ok=True)
        container = f"prism-os-{uuid.uuid4().hex[:12]}"
        cmd = [
            "docker",
            "run",
            "--rm",
            "--name",
            container,
            *SANDBOX_OPTS,
            "--user",
            f"{os.getuid()}:{os.getgid()}",
            "-v",
            f"{script.parent}:/sandbox:ro",
            "-v",
            f"{stat_path.parent}:/out",
            self.image,
            "sh",
            "-c",
            f"ulimit -S -t {timeout}; ulimit -H -t {timeout + 10}; "
            f"oscript -codestat=/out/{stat_path.name} /sandbox/{script.name}",
        ]
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, timeout=timeout * WALL_FACTOR + 10
            )
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "rm", "-f", container], capture_output=True)
            return ExecResult(timed_out=True)
        res = _with_cpu_flag(proc)
        if k:
            measure_cache.put(k, {**res.model_dump(), "_stat": _read_text(stat_path)})
        return res


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


Runner = LocalRunner | DockerRunner


def get_runner(mode: str | None = None) -> Runner:
    """Фабрика по режиму: аргумент → env PRISM_RUNNER → docker (песочница по умолчанию)."""
    mode = (mode or os.environ.get("PRISM_RUNNER") or "docker").lower()
    if mode == "local":
        return LocalRunner()
    if mode == "docker":
        return DockerRunner()
    raise ValueError(f"неизвестный режим исполнения: {mode!r} (local | docker)")
