"""Сведения о среде харнесса на момент запуска генерации или оценки."""

import hashlib
import platform
import shutil
import subprocess
from pathlib import Path

from harness import PRISM, __version__


def _revision(root: Path) -> str | None:
    if not (root / ".git").exists():
        return None
    git = shutil.which("git")
    if not git:
        return None
    try:
        return subprocess.check_output(  # noqa: S603 — фиксированная команда без shell
            [git, "rev-parse", "--verify", "HEAD"],
            cwd=root,
            stderr=subprocess.DEVNULL,
            timeout=3,
            text=True,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def runtime_snapshot(root: Path = PRISM) -> dict[str, str | None]:
    """Вызывать один раз на запуск. Установленный пакет может быть без Git и uv.lock."""
    try:
        lock_hash = hashlib.sha256((root / "uv.lock").read_bytes()).hexdigest()
    except OSError:
        lock_hash = None
    return {
        "harness_version": __version__,
        "git_revision": _revision(root),
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "dependency_lock_sha256": lock_hash,
    }
