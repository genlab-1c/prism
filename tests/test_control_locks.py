"""Проверка условий блокировки в манифестах без запуска платформы."""

from types import SimpleNamespace

import pytest
import yaml

from harness.bank.validation import load_controls
from harness.schemas.controls import ControlManifest


def test_lock_expectation_must_reference_control():
    with pytest.raises(ValueError, match="missing.bsl"):
        ControlManifest(total=1, passed={"valid.bsl": 1}, lock_before_read={"missing.bsl": False})


def test_lock_expectation_requires_tracing(tmp_path):
    folder = tmp_path / "controls"
    folder.mkdir()
    manifest = {"total": 1, "passed": {"early.bsl": 1}, "lock_before_read": {"early.bsl": False}}
    (folder / "manifest.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
    (folder / "early.bsl").write_text("Процедура Провести()\nКонецПроцедуры", encoding="utf-8")
    task = SimpleNamespace(dir=tmp_path, lock_order_check=False, entry_point_patterns=["Провести"])
    with pytest.raises(ValueError, match="lock_order_check"):
        load_controls(task)
    task.lock_order_check = True
    assert load_controls(task).lock_before_read == {"early.bsl": False}
