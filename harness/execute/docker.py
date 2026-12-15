"""Общий запуск одноразовых контейнеров без сети."""

import subprocess
import time
import uuid
from contextlib import suppress

from harness.utils import diagnostics as diag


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
    start = time.monotonic()
    diag.log.debug("container_start", extra={"timeout": timeout})
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
        report = diag.log.warning if result.returncode in (125, 126, 127, 137) else diag.log.debug
        report(
            "container_finish",
            extra={
                "exit_code": result.returncode,
                "elapsed_ms": round((time.monotonic() - start) * 1000),
            },
        )
        return result
    except OSError as exc:
        diag.log.error("container_failed", extra={"error_type": type(exc).__name__})
        raise
    except subprocess.TimeoutExpired:
        diag.log.warning("container_timeout", extra={"timeout": timeout})
        # Недоступный демон не должен скрыть исходный таймаут или повесить очистку.
        with suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=10)
        raise
