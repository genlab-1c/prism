"""Упаковка/приём результата (prism submit) — отпечаток совместимости и round-trip."""

from __future__ import annotations

import json

import pytest

from harness.cli import build_parser
from harness.evaluation import store
from harness.generate.hashing import compute_hash
from harness.report import submit


@pytest.fixture(autouse=True)
def isolated_results(tmp_path, monkeypatch):
    monkeypatch.setattr(submit, "PRISM", tmp_path)
    monkeypatch.setattr(store, "PRISM", tmp_path)


def _auto_result() -> dict:
    """Минимальная авто-оценка L1 в формате results/auto/*.json."""
    return {
        "experiment_id": "experiment_A_20260101_000000",
        "evaluator_id": "auto_l1",
        "edition": "core",
        "runner": "local",
        "syntax_analyzer": "bsl-ls 0.29.0",
        "protocol_version": "1.4.0",
        "constitution_version": "1.3.0",
        "tasks": [
            {
                "task_id": "A1",
                "model_id": "ds/x",
                "model_name": "DeepSeek",
                "runs": [
                    {"run_index": 0, "scores": {"S": 10, "M": 10, "O": 10, "Q": 10}, "detail": {}}
                ],
            },
            {
                "task_id": "A1",
                "model_id": "g/x",
                "model_name": "Gemini",
                "runs": [
                    {"run_index": 0, "scores": {"S": 10, "M": 10, "O": 10, "Q": 10}, "detail": {}}
                ],
            },
        ],
    }


def test_fingerprint_is_stable_and_hex():
    fp1 = submit.benchmark_fingerprint()
    fp2 = submit.benchmark_fingerprint()
    assert fp1 == fp2  # детерминирован
    assert len(fp1) == 64 and all(c in "0123456789abcdef" for c in fp1)


def test_build_then_verify_roundtrip_compatible(tmp_path):
    auto = tmp_path / "auto.json"
    auto.write_text(json.dumps(_auto_result()), encoding="utf-8")

    out, sub = submit.build_submission(auto, created="2026-01-01T00:00:00")
    assert out.exists()
    assert sub["compat_hash"] == submit.benchmark_fingerprint()
    assert sub["models"] == ["DeepSeek", "Gemini"]
    assert sub["versions"]["protocol"] == "1.4.0"

    info = submit.verify_submission(out)
    assert info["compatible"] is True


def test_verify_detects_other_version(tmp_path):
    auto = tmp_path / "auto.json"
    auto.write_text(json.dumps(_auto_result()), encoding="utf-8")
    out, _ = submit.build_submission(auto)

    doc = json.loads(out.read_text(encoding="utf-8"))
    doc["compat_hash"] = "0" * 64  # как будто прогон на другой версии бенчмарка
    out.write_text(json.dumps(doc), encoding="utf-8")

    info = submit.verify_submission(out)
    assert info["compatible"] is False


def test_apply_writes_into_results_auto(tmp_path):
    auto = tmp_path / "auto.json"
    auto.write_text(json.dumps(_auto_result()), encoding="utf-8")
    _, sub = submit.build_submission(auto)

    dest = submit.apply_submission(sub)
    assert (
        dest
        == tmp_path
        / "results"
        / "auto"
        / "prism-1.0-0626"
        / "experiment_A_20260101_000000_auto_l1.json"
    )
    assert (
        json.loads(dest.read_text(encoding="utf-8"))["experiment_id"]
        == "experiment_A_20260101_000000"
    )


def package(tmp_path):
    path = tmp_path / "auto.json"
    path.write_text(json.dumps(_auto_result()))
    return submit.build_submission(path)[1]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("protocol_version", "1.1.0"),
        ("constitution_version", "1.0.0"),
        ("experiment_id", "../invalid"),
        ("tasks", []),
        ("evaluator_id", "manual"),
    ],
)
def test_build_rejects_incompatible_result(tmp_path, field, value):
    auto = tmp_path / "auto.json"
    auto.write_text(json.dumps({**_auto_result(), field: value}))
    with pytest.raises(ValueError):
        submit.build_submission(auto)
    assert not (tmp_path / "results").exists()


@pytest.mark.parametrize(
    ("field", "value"),
    [("schema_version", 99), ("experiment_id", "other"), ("compat_hash", "bad"), ("models", [])],
)
def test_direct_apply_checks_package(tmp_path, field, value):
    sub = package(tmp_path)
    sub[field] = value
    with pytest.raises(ValueError):
        submit.apply_submission(sub)
    assert not (tmp_path / "results/auto").exists()


def test_submit_checks_quality_and_attempts(tmp_path):
    sub = package(tmp_path)
    runs = sub["result"]["tasks"][0]["runs"]
    runs[0]["scores"]["Q"] = 0
    with pytest.raises(ValueError, match="Q"):
        submit.apply_submission(sub)
    runs[0]["scores"]["Q"] = 10
    runs.append(runs[0])
    with pytest.raises(ValueError, match="дубликат"):
        submit.apply_submission(sub)


def test_import_does_not_replace_local_scores(tmp_path):
    sub = package(tmp_path)
    dest = submit.apply_submission(sub)
    original = dest.read_bytes()
    assert submit.apply_submission(sub) == dest
    sub["result"]["tasks"][0]["runs"][0]["scores"].update(M=4, Q=8)
    with pytest.raises(ValueError, match="Уже существует"):
        submit.apply_submission(sub)
    assert dest.read_bytes() == original


def test_submit_release_and_snapshot(tmp_path):
    auto = tmp_path / "auto.json"
    data = _auto_result()
    auto.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="--release"):
        submit.build_submission(auto, release="prism-1.1-1226")
    data.update(release="prism-1.1-1226", experiment_id="experiment_B_preview")
    for group in data["tasks"]:
        group["task_id"] = "P1-1-001"
    data["audit"] = submit.snapshot(submit.load_tasks(release=data["release"]), data["release"])
    data["audit"]["generation_pinned"] = True
    auto.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="Версии протокола"):
        submit.build_submission(auto, release=data["release"])
    data["protocol_version"] = "1.5.0"
    data["constitution_version"] = "1.4.0"
    auto.write_text(json.dumps(data))
    path, sub = submit.build_submission(auto, release=data["release"])
    assert submit.verify_submission(path)["compatible"]
    sub["result"]["audit"]["scoring"] = {}
    with pytest.raises(ValueError, match="Снимок"):
        submit.apply_submission(sub)


def test_cli_rejects_apply_without_verify():
    from harness.cli import main

    assert main(["submit", "--apply"]) == 2


def test_cli_archive_reports_limits(tmp_path, capsys):
    from harness.cli import main

    path = tmp_path / "package.json"
    path.write_text(json.dumps(package(tmp_path)))
    assert main(["submit", "--release", "prism-1.0-0626", "--verify", str(path)]) == 0
    assert "нет снимка" in capsys.readouterr().out


@pytest.fixture
def submission_pair(tmp_path, monkeypatch):
    monkeypatch.setattr(submit, "PRISM", tmp_path)
    result = _auto_result()
    result["tasks"][1]["task_id"] = "A2"
    response = "Описание\n```bsl\nВозврат 1;   \n```"
    successful = {
        **result["tasks"][0]["runs"][0],
        "run_index": 0,
        "response_hash": compute_hash(response),
    }
    failed = {
        "scores": dict.fromkeys(["S", "M", "O", "Q"]),
        "detail": {},
        "run_index": 1,
        "response_hash": "",
    }
    result["tasks"][0]["runs"] = [successful, failed]
    result["tasks"][1]["runs"] = [successful]
    generations = {
        "experiment_name": result["experiment_id"],
        "task_results": [
            {**result["tasks"][1], "runs": [{**successful, "response": response}]},
            {
                **result["tasks"][0],
                "runs": [
                    {**failed, "response": "", "success": False},
                    {**successful, "response": response},
                ],
            },
        ],
    }
    auto_path = tmp_path / "auto.json"
    auto_path.write_text(json.dumps(result), encoding="utf-8")
    submission_path, submission = submit.build_submission(auto_path)
    generations_path = tmp_path / "experiment.json"
    generations_path.write_text(json.dumps(generations), encoding="utf-8")
    return submission_path, submission, generations_path, generations


def test_verify_matches_generations_regardless_of_order(submission_pair):
    submission_path, _, generations_path, _ = submission_pair
    info = submit.verify_submission(submission_path, generations_path)
    assert info["compatible"] is True
    assert info["verified_runs"] == 3


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("task_id", "A99", "состав задач и прогонов различается"),
        ("runs", [{"run_index": 99}], "состав задач и прогонов различается"),
        ("runs", [{"run_index": 0}, {"run_index": 0}], "повтор прогона"),
        ("response", "Возврат 2;", "файл генераций: response_hash"),
    ],
)
def test_verify_rejects_mismatched_generations(submission_pair, field, value, message):
    submission_path, _, generations_path, generations = submission_pair
    task = generations["task_results"][0]
    if field == "response":
        task["runs"][0][field] = value
    else:
        task[field] = value
    generations_path.write_text(json.dumps(generations), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        submit.verify_submission(submission_path, generations_path)


def test_verify_rejects_other_experiment(submission_pair):
    submission_path, _, generations_path, generations = submission_pair
    generations["experiment_name"] = "experiment_A_20260102_000000"
    generations_path.write_text(json.dumps(generations), encoding="utf-8")
    with pytest.raises(ValueError, match="идентификаторы эксперимента"):
        submit.verify_submission(submission_path, generations_path)


def test_verify_blocks_apply_when_submission_hash_differs(submission_pair, tmp_path, capsys):
    submission_path, submission, generations_path, _ = submission_pair
    submission["result"]["tasks"][0]["runs"][0]["response_hash"] = "0" * 64
    submission_path.write_text(json.dumps(submission), encoding="utf-8")
    args = build_parser().parse_args(
        [
            "submit",
            "--verify",
            str(submission_path),
            "--generations",
            str(generations_path),
            "--apply",
        ]
    )
    assert args.func(args) == 1
    assert "submission: response_hash не совпадает" in capsys.readouterr().out
    assert not (tmp_path / "results" / "auto").exists()


@pytest.mark.parametrize("checkout, sent", [(b"\n", b"\r\n"), (b"\r\n", b"\n")])
def test_open_snapshot_accepts_only_line_ending_changes(tmp_path, monkeypatch, checkout, sent):
    from hashlib import sha256
    from types import SimpleNamespace

    source = b"first\nsecond\n"
    task_dir = tmp_path / "task"
    task_dir.mkdir()
    tasks = {"shown": SimpleNamespace(dir=task_dir)}

    def inputs(eol):
        digest = sha256(source.replace(b"\n", eol)).hexdigest()
        return {
            "split": "open",
            "packages": {"shown": {"tests.bsl": digest}},
            "scoring": {"scorer.py": digest},
            "generation": {"params.yaml": digest},
        }

    for path in (task_dir / "tests.bsl", tmp_path / "scorer.py", tmp_path / "params.yaml"):
        path.write_bytes(source.replace(b"\n", checkout))
    monkeypatch.setattr(submit, "snapshot", lambda *a, **kw: inputs(checkout))

    def verify(audit):
        submit._check_snapshot({"audit": audit}, tasks, "test", None)

    verify(inputs(sent))
    for section in ("generation", "scoring", "packages"):
        changed = inputs(sent)
        changed[section] = {}
        with pytest.raises(ValueError, match="Снимок"):
            verify(changed)
    with pytest.raises(ValueError, match="Снимок"):
        verify(dict(inputs(sent), split="all"))
    for data in (b"first\nsecond", b"first \nsecond\n", b"first\nsecond\r\n"):
        (tmp_path / "scorer.py").write_bytes(data)
        with pytest.raises(ValueError, match="Снимок"):
            verify(inputs(sent))
