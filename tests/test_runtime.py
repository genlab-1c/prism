"""Версии харнесса и совместимость архивных попыток."""

import hashlib
import platform

from harness.generate.runner.results import RunResult
from harness.utils.runtime import runtime_snapshot


def test_runtime_snapshot_without_git(tmp_path):
    snapshot = runtime_snapshot(tmp_path)
    assert snapshot["python_version"] == platform.python_version()
    assert snapshot["python_implementation"] == platform.python_implementation()
    assert snapshot["git_revision"] is None
    assert snapshot["dependency_lock_sha256"] is None
    (tmp_path / "uv.lock").write_bytes(b"lock")
    assert (
        runtime_snapshot(tmp_path)["dependency_lock_sha256"] == hashlib.sha256(b"lock").hexdigest()
    )


def test_old_attempts_keep_original_runtime():
    assert RunResult(run_index=0).runtime is None
    old = RunResult(run_index=0, runtime={"python_version": "3.12.6"})
    assert RunResult.model_validate_json(old.model_dump_json()).runtime == old.runtime
