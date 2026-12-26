"""Инструмент осей S/O: BSL Language Server в режиме analyze → JSON-диагностики.

Два режима, как у раннера OneScript (execute/runner.py) — выбор через env PRISM_BSL:
  docker — образ prism-bsl-ls (docker/bsl-ls.Dockerfile): JRE внутри, без сети,
           код смонтирован read-only. ДЕФОЛТ — ради воспроизводимости и единого
           пинового JRE.
  local  — java -jar из tools/ прямо на хосте (нужен JRE 21+). Для своей разработки
           (явно: --bsl local или PRISM_BSL=local).

BSL LS только ПАРСИТ код (не исполняет), поэтому риск ниже, чем у M, и local на хосте
допустим даже для чужого кода — но дефолт держим в Docker заодно с раннером оси M.

Один батч-запуск на всё дерево исходников (старт JVM ~секунды — per-file дорого).
Отчёт: <out_dir>/bsl-json.json, fileinfos[{path, diagnostics[{code, severity, …}]}].

Гейтинг как у раннера: инструмент недоступен → ось S/O «не измерена» (score=None),
НЕ ноль (решается выше по стеку, в оркестраторе).
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from urllib.parse import unquote, urlparse

from pydantic import BaseModel

from harness import PRISM
from harness.execute.docker import image_available, run_container
from harness.execute.environment import current

VERSION = "0.29.0"
JAR = PRISM / "tools" / f"bsl-language-server-{VERSION}-exec.jar"
DOCKER_IMAGE = f"prism-bsl-ls:{VERSION}"
TIMEOUT_S = 600

# Кандидаты на java 21+ (jar собран под Java 21): типовые пути дистрибутива.
# PRISM_JAVA читается в java_bin() при каждом вызове: .env подгружается позже импорта модуля.
_JAVA_CANDIDATES = [
    "/usr/lib/jvm/java-21-openjdk/bin/java",
    "/usr/lib/jvm/java-24-openjdk/bin/java",
]

# Аргументы analyze, общие для обоих режимов (пути src/out подставляет режим)
_ANALYZE = ["analyze", "--silent", "--reporter", "json"]


def java_bin() -> str | None:
    """Первый существующий java из кандидатов (None — не нашли). PRISM_JAVA — приоритет."""
    for cand in (os.environ.get("PRISM_JAVA"), *_JAVA_CANDIDATES):
        if cand and Path(cand).exists():
            return cand
    return None


class LocalBSL(BaseModel):
    """BSL LS на хосте: java -jar из tools/."""

    name: str = "local"
    version: str = VERSION

    @property
    def jar(self):
        return (
            JAR
            if self.version == VERSION
            else PRISM / "tools" / f"bsl-language-server-{self.version}-exec.jar"
        )

    def available(self) -> bool:
        return self.jar.exists() and java_bin() is not None

    def unavailable_reason(self) -> str:
        if not self.jar.exists():
            return f"нет {self.jar.name} — ./tools/get-bsl-ls.sh"
        return "не найден java 21+ — задайте PRISM_JAVA"

    def describe(self) -> str:
        return f"BSL LS {self.version} · {java_bin()} (local)"

    def analyze(self, src_dir: Path, out_dir: Path) -> dict[str, list[dict]]:
        # На Windows CWD процесса может быть на другом диске, чем src: BSL LS падает
        # в relativize. Запускаем JVM с рабочим каталогом = src (как в Docker).
        src_dir, out_dir = src_dir.resolve(), out_dir.resolve()
        cmd = [
            java_bin(),
            "-jar",
            str(self.jar),
            *_ANALYZE,
            "--srcDir",
            str(src_dir),
            "--outputDir",
            str(out_dir),
        ]
        return _run_and_parse(cmd, out_dir, cwd=src_dir)


class DockerBSL(BaseModel):
    """BSL LS в песочнице: JRE внутри образа, без сети, ro-mount исходников."""

    name: str = "docker"
    version: str = VERSION
    image: str = DOCKER_IMAGE

    def available(self) -> bool:
        return image_available(self.image)

    def unavailable_reason(self) -> str:
        return (
            f"нет docker-образа {self.image} — "
            f"docker build -t {self.image} -f docker/bsl-ls.Dockerfile ."
        )

    def describe(self) -> str:
        return f"BSL LS {self.version} · {self.image} (docker)"

    def analyze(self, src_dir: Path, out_dir: Path) -> dict[str, list[dict]]:
        src_dir, out_dir = src_dir.resolve(), out_dir.resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        # --user uid хоста: чтобы bsl-json.json в /out был читаем на хосте (как DockerRunner)
        uid, gid = getattr(os, "getuid", lambda: 0)(), getattr(os, "getgid", lambda: 0)()
        cmd = [
            "--user",
            f"{uid}:{gid}",
            "-v",
            f"{src_dir}:/src:ro",
            "-v",
            f"{out_dir}:/out",
            self.image,
            *_ANALYZE,
            "--srcDir",
            "/src",
            "--outputDir",
            "/out",
        ]
        return _run_and_parse(cmd, out_dir, docker=True)


BSL = LocalBSL | DockerBSL


def get_analyzer(mode: str | None = None) -> BSL:
    """Фабрика по режиму: аргумент → env PRISM_BSL → docker (песочница по умолчанию)."""
    mode = (mode or os.environ.get("PRISM_BSL") or "docker").lower()
    runtime = current()
    tool = runtime.profile.tools.bsl_ls if runtime else None
    version = tool.version if tool else VERSION
    if mode == "local":
        return LocalBSL(version=version)
    if mode == "docker":
        return DockerBSL(version=version, image=f"prism-bsl-ls:{version}" if tool else DOCKER_IMAGE)
    raise ValueError(f"неизвестный режим BSL LS: {mode!r} (local | docker)")


# ── фасад (стабильный модульный API для оркестратора/чека) ───────────────────


def available() -> bool:
    return get_analyzer().available()


def unavailable_reason() -> str:
    return get_analyzer().unavailable_reason()


def describe() -> str:
    return get_analyzer().describe()


def analyze(src_dir: Path, out_dir: Path) -> dict[str, list[dict]]:
    """Прогнать BSL LS (режим из PRISM_BSL) по дереву src_dir; {имя_файла: диагностики}.

    Ключ — basename: BSL LS пишет пути относительно своего CWD, а батч идёт по
    плоской папке с уникальными именами (их гарантирует вызывающий, оркестратор).
    """
    return get_analyzer().analyze(src_dir, out_dir)


# ── внутреннее ───────────────────────────────────────────────────────────────


def _run_and_parse(
    cmd: list[str],
    out_dir: Path,
    *,
    docker: bool = False,
    cwd: Path | None = None,
) -> dict[str, list[dict]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir / "bsl-json.json"
    report_path.unlink(missing_ok=True)
    if docker:
        proc = run_container(cmd, prefix="bsl", timeout=TIMEOUT_S)
    else:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TIMEOUT_S,
            cwd=str(cwd) if cwd else None,
        )
    if not report_path.exists():
        raise RuntimeError(
            f"BSL LS не создал отчёт (rc={proc.returncode}).\nstderr: {proc.stderr[-2000:]}"
        )
    report = _read_json(report_path)
    return {
        _basename(info["path"]): [_norm(d) for d in info.get("diagnostics", [])]
        for info in report.get("fileinfos", [])
    }


def _basename(raw: str) -> str:
    """Имя файла из пути BSL LS (бывает file:// URI)."""
    if raw.startswith("file://"):
        raw = unquote(urlparse(raw).path)
    return Path(raw).name


def _norm(diag: dict) -> dict:
    """Диагностика → {code, severity, message, line}. code бывает Either-объектом."""
    code = diag.get("code")
    if isinstance(code, dict):
        code = code.get("stringValue") or code.get("left") or code.get("right") or str(code)
    start = diag.get("range", {}).get("start", {})
    return {
        "code": str(code),
        "severity": str(diag.get("severity", "")).lower(),  # error|warning|information|hint
        "message": diag.get("message", ""),
        "line": start.get("line", -1) + 1,
    }


def _read_json(path: Path) -> dict:
    import json

    return json.loads(path.read_text(encoding="utf-8-sig"))
