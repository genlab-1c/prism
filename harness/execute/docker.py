"""Общий запуск одноразовых контейнеров без сети."""

import subprocess
import uuid
from contextlib import suppress


def image_available(image: str) -> bool:
    try:
        return (
            subprocess.run(
                ["docker", "image", "inspect", image], capture_output=True, timeout=10
            ).returncode
            == 0
        )
    except (subprocess.TimeoutExpired, OSError):
        return False


def run_container(
    args: list[str], *, prefix: str, timeout: int
) -> subprocess.CompletedProcess[str]:
    """При таймауте subprocess завершает клиент Docker, сам контейнер нужно остановить."""
    name = f"prism-{prefix}-{uuid.uuid4().hex[:12]}"
    command = ["docker", "run", "--rm", "--name", name, "--network=none", *args]
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        # Недоступный демон не должен скрыть исходный таймаут или повесить очистку.
        with suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=10)
        raise
