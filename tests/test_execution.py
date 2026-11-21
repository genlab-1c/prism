"""Общий запуск инструментов и изоляция результатов повторных измерений."""

import subprocess

import pytest

from harness.execute import bsl_ls, docker, runner
from harness.execute.onec import runner as onec


def test_all_tools_handle_unavailable_docker(monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError

    monkeypatch.setattr(subprocess, "run", missing)
    assert not runner.DockerRunner().available()
    assert not bsl_ls.DockerBSL().available()
    assert not onec.available()


def test_timeout_stops_only_its_container_and_preserves_original_error(monkeypatch):
    calls = []

    def stalled(cmd, **kwargs):
        calls.append(cmd)
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(subprocess, "run", stalled)
    with pytest.raises(subprocess.TimeoutExpired) as error:
        docker.run_container(["image"], prefix="test", timeout=15)
    start, cleanup = calls
    assert "--network=none" in start
    assert cleanup == ["docker", "rm", "-f", start[start.index("--name") + 1]]
    assert error.value.timeout == 15


def test_old_bsl_report_cannot_mask_failed_run(tmp_path, monkeypatch):
    (tmp_path / "bsl-json.json").write_text('{"fileinfos":[]}')
    monkeypatch.setattr(
        subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "error")
    )
    with pytest.raises(RuntimeError, match="не создал отчёт"):
        bsl_ls.DockerBSL().analyze(tmp_path / "src", tmp_path)


def test_docker_failure_is_retried(tmp_path, monkeypatch):
    script = tmp_path / "hello.os"
    script.write_text("test")
    codes = iter([125, 0])
    monkeypatch.setattr(
        subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, next(codes), "", "")
    )
    backend = runner.DockerRunner()
    assert backend.run_os(script).rc == 125
    assert backend.run_os(script).rc == 0


@pytest.mark.parametrize("backend", [runner.DockerRunner(), runner.LocalRunner()])
def test_missing_counters_do_not_reuse_previous_file(tmp_path, monkeypatch, backend):
    script = tmp_path / "hello.os"
    script.write_text("test")
    report = tmp_path / "report.json"
    report.write_text("stale")
    calls = []

    def success_without_report(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "OK", "")

    monkeypatch.setattr(subprocess, "run", success_without_report)
    for _ in range(2):
        backend.run_os_codestat(script, report)
        assert not report.exists()
    assert len(calls) == 2


@pytest.mark.slow
@pytest.mark.parametrize("backend", [runner.DockerRunner(), runner.LocalRunner()])
def test_codestat_paths_with_spaces(tmp_path, backend):
    if not backend.available():
        pytest.skip(backend.unavailable_reason())
    script = tmp_path / "hello world.os"
    script.write_text('Сообщить("PRISM_OK");\n', encoding="utf-8")
    stat = tmp_path / "reports" / "hello world.json"
    assert backend.check_os(script).rc == 0
    result = backend.run_os_codestat(script, stat)
    assert result.rc == 0 and "PRISM_OK" in result.stdout
    assert stat.stat().st_size > 0
