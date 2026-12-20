"""Проверка R4 на временном хранилище, без сети и закрытых пакетов."""

import hashlib
import json
from types import SimpleNamespace

import pytest

from harness.experiments import registry
from harness.experiments.revisions import digest
from harness.generate.hashing import compute_hash
from harness.report import leaderboard_md, publications
from harness.report.model_stats import model_stats
from harness.report.open_details import open_details
from harness.report.publish import aggregate
from harness.score.metrics import evaluation_for
from harness.stats import boards

RELEASE = "prism-1.1-1226"


def test_two_publications_replacement_and_interrupted_write(tmp_path, monkeypatch):
    root = tmp_path / "results"
    private = tmp_path / "private"
    path = root / "public" / f"{RELEASE}.json"

    def publish(key, value, reason=None):
        row = {
            "tasks": 2,
            "attempts": 4,
            "coverage": 1,
            "scores": dict.fromkeys("SMOPQ", round(value, 4)),
        }
        payload = dict(
            release=RELEASE,
            protocol_version="1.5.0",
            constitution_version="1.4.0",
            models=[{"model": key, "all": row}],
        )
        return publications.admit(
            root,
            private,
            payload,
            dict(experiment_name="private-" + key),
            dict(value=value),
            {key: value},
            reason=reason,
        )

    first = publish("a", 8)
    second = publish("b", 8.00001)
    assert publish("a", 8) == second
    assert [r["model"] for r in second["models"]] == ["b", "a"]
    assert "private-" not in path.read_text()
    with pytest.raises(ValueError, match="replace-reason"):
        publish("a", 9)
    assert registry.read(path) == second
    with monkeypatch.context() as m:

        def fail(*args):
            raise OSError("no space")

        m.setattr(publications, "write_json_atomic", fail)
        with pytest.raises(OSError):
            publish("a", 9, "пересчёт")
    assert registry.read(path) == second
    final = publish("a", 9, "пересчёт")
    assert [r["model"] for r in final["models"]] == ["a", "b"]
    for current, previous in [(final, second), (second, first)]:
        record = registry.read(
            private / "registry" / RELEASE / current["revision"] / "registry.json"
        )
        assert record["parent"] == previous["revision"]
        assert record["public"] == {k: v for k, v in current.items() if k != "revision"}
    manifest = dict(id=RELEASE, title="Bank", category="B", status="open")
    monkeypatch.setattr(boards, "PRISM", tmp_path)
    monkeypatch.setattr(leaderboard_md, "PRISM", tmp_path)
    monkeypatch.setattr(boards.releases, "registered", lambda: [manifest])
    monkeypatch.setattr(boards.releases, "manifest", lambda *_: manifest)
    monkeypatch.setattr(
        boards.releases, "defaults", lambda: SimpleNamespace(legacy_release="legacy")
    )
    monkeypatch.setattr(boards, "newest_autos", lambda **kw: pytest.fail("чтение последнего файла"))
    (board,) = boards.boards(RELEASE)
    assert [row[0] for row in board.ranking] == ["a", "b"]
    (page,) = leaderboard_md.write(RELEASE)
    assert "| 1 | a |" in page.read_text() and "| 2 | b |" in page.read_text()


@pytest.mark.parametrize("outcome", ["refused", "token_limit"])
def test_official_q_and_no_solution(outcome):
    const, _ = evaluation_for(RELEASE)
    tasks = {
        tid: SimpleNamespace(id=tid, category="B", optimization_applicable=True)
        for tid in ("a", "b")
    }
    sections = {"open": {"a"}, "holdout": {"b"}, "all": set(tasks)}
    raw, scored = [], []
    for tid, values in [("a", [10, None]), ("b", [8, 6])]:
        pair = dict(model_id="m", task_id=tid)
        answers, runs = [], []
        for index, q in enumerate(values):
            code = "solution" if q else ""
            fields = dict(
                run_index=index,
                outcome="solution" if q else outcome,
                response_hash=compute_hash(code) if q else "",
            )
            answers.append(
                dict(
                    **fields,
                    success=q is not None,
                    response=code,
                    finish_reason="length" if outcome == "token_limit" else "stop",
                )
            )
            runs.append(dict(**fields, scores=dict.fromkeys("SMOPQ", q), detail={}))
        raw.append(dict(**pair, total_cost=0, runs=answers))
        scored.append(dict(**pair, runs=runs))

    def summarize():
        return aggregate(
            {"task_results": raw}, {"tasks": scored}, {"m": ("public", 2)}, sections, tasks, const
        )[0]

    row = summarize()
    assert row["open"]["scores"]["Q"] == 5
    assert row["all"]["scores"] == dict(S=8, M=8, O=8, P=8, Q=6)
    assert row["all"]["solutions"] == 3 and row["all"][outcome] == 1
    assert row["all"]["coverage"] == 0.75
    assert row["all"]["accepted"] == row["all"]["solved"] == 1
    assert scored[0]["runs"][1]["scores"]["Q"] is None
    trial = raw[0]["runs"][0]
    scored[0]["runs"][0]["trial_sha256"] = digest(trial)
    assert summarize() == row
    trial["response"] += " "
    with pytest.raises(ValueError, match="другому испытанию"):
        summarize()
    trial["response"] = trial["response"].rstrip()
    raw[0]["runs"][1]["outcome"] = "unresolved"
    with pytest.raises(ValueError, match="Исход"):
        summarize()


def test_other_endpoint_and_broken_source_do_not_change_summary(tmp_path):
    root, private = tmp_path / "public-root", tmp_path / "private"
    path = root / "public" / f"{RELEASE}.json"

    def add(key, endpoint, reason=None):
        row = dict(model=key, model_key="same", provider="gateway", inference=endpoint)
        return publications.admit(
            root,
            private,
            dict(release=RELEASE, models=[row]),
            dict(experiment_name=endpoint),
            dict(value=7),
            {key: 7},
            reason=reason,
        )

    initial = add("key", "first")
    for key in ("key", "other_key"):
        with pytest.raises(ValueError, match="маршрут"):
            add(key, "second", "пересчёт")
        assert registry.read(path) == initial
    source = next(private.rglob("generations.json"))
    source.write_text("{}")
    with pytest.raises(ValueError, match="источник"):
        add("key", "first")
    assert registry.read(path) == initial


@pytest.mark.parametrize("changed", ["generation", "scoring", "packages"])
def test_new_model_must_match_retained_protocol(tmp_path, changed):
    root, private = tmp_path / "public-root", tmp_path / "private"
    path = root / "public" / f"{RELEASE}.json"

    def add(model, **overrides):
        audit = dict(generation="g", scoring="s", packages="p", generation_routes={model: {}})
        return publications.admit(
            root,
            private,
            dict(release=RELEASE, models=[dict(model=model)]),
            dict(experiment_name=model, audit=audit | overrides),
            dict(value=7),
            {model: 7},
        )

    initial = add("a")
    with pytest.raises(ValueError, match="условия"):
        add("b", **{changed: "different"})
    assert registry.read(path) == initial
    assert len(add("b")["models"]) == 2


def test_collecting_isolated_by_bank_size_and_separate_from_admission(tmp_path):
    root, private = tmp_path / "results", tmp_path / "private"

    def export(key, q, opened=16):
        return publications.admit(
            root,
            private,
            dict(
                release=RELEASE,
                collecting={"open": opened, "closed": 10},
                models=[dict(model=key, model_key=key, scores={"Q": round(q, 4)})],
            ),
            dict(experiment_name="private-" + key),
            dict(value=q),
            {key: q},
        )

    export("first", 4)
    merged = export("second", 4.00001)
    assert export("second", 4.00001) == merged
    assert [r["model"] for r in merged["models"]] == ["second", "first"]
    with pytest.raises(ValueError, match="replace-reason"):
        export("first", 9)
    assert len(export("first", 5, opened=17)["models"]) == 1
    assert registry.read(root / "collecting" / RELEASE / "16-10.json") == merged
    assert publications.read_public(root, RELEASE) is None
    assert not (root / "public").exists()


def test_api_cost_requires_full_coverage():
    from harness.report.publish import _cost_summary

    calls = [{"cost_usd": 0.00000001}, {"cost_usd": 0.002}]
    pairs = [{"total_cost": 1, "runs": [{"api_requests": calls}]}]
    assert _cost_summary(pairs) == dict(
        cost_usd=0.00200001, cost_source="api", estimated_cost_usd=1
    )
    calls.append({})
    assert _cost_summary(pairs) == dict(cost_usd=1, cost_source="estimate")


def test_open_details_only_pairs_public_attempts_and_strips_private_fields():
    pair = {"model_id": "model", "task_id": "visible"}
    hidden = {"model_id": "model", "task_id": "PRIVATE", "runs": []}
    first = {
        "run_index": 0,
        "outcome": "solution",
        "response": "Возврат 1;",
        "reasoning": "PRIVATE",
        "api_requests": [{"stage": "metadata", "cost_usd": 0.01, "request_id": "PRIVATE"}],
        "context_trace": [
            {"kind": "model", "reasoning": "PRIVATE"},
            {
                "kind": "tool",
                "name": "get_object_structures",
                "arguments": {"names": ["Продажи"], "extra": "PRIVATE"},
                "result": "Дата",
            },
        ],
    }
    second = {"run_index": 1, "outcome": "token_limit", "response": "PRIVATE"}
    answers = {"task_results": [hidden, pair | {"runs": [second, first]}]}
    grade = {
        "run_index": 0,
        "scores": {"Q": 3, "M": 0},
        "detail": {
            "M": {"log": "тест1 {ОбщийМодуль.КодКандидата.Модуль(7)}: Ошибка;PRIVATE"},
            "O": {"unmeasured": "gated_by_m"},
        },
    }
    limit = {"run_index": 1, "scores": {"Q": None}, "detail": {}}
    scores = {"tasks": [pair | {"runs": [grade, limit]}, hidden]}
    args = (answers, scores, {"model": ("key", 2)}, {"visible"}, 5)
    digest_hex, content = open_details(*args)["key"]
    assert hashlib.sha256(content).hexdigest() == digest_hex
    assert b"PRIVATE" not in content
    answers["task_results"][1]["runs"].reverse()
    assert open_details(*args)["key"] == (digest_hex, content)
    (task,) = json.loads(content)
    a, b = task["runs"]
    assert a["context_cost"] == 0.01 and a["calls"] == a["rounds"] == 1
    assert a["detail"]["code"] == "Возврат 1;"
    assert a["detail"]["errors"] == [{"line": 7, "message": "Ошибка", "tests": [1]}]
    assert a["detail"]["trace"][1]["arguments"] == {"names": ["Продажи"]}
    assert a["scores"]["Q"] == 3 and b["scores"]["Q"] is None
    assert b["detail"]["code"] == ""


def test_model_stats_private_fields_and_incomplete_api_usage():
    call = dict(
        status=200,
        stage="code",
        route_status="verified",
        tokens_input=11,
        tokens_output=7,
        tokens_cached=5,
        reasoning_tokens=4,
        cost_usd=0.01,
        request_id="PRIVATE",
    )
    answer = dict(
        run_index=0,
        outcome="solution",
        system_fingerprint="",
        context_trace=[dict(kind="tool", name="PRIVATE", duplicate=True)],
        context_objects=["PRIVATE"],
        context_stop="PRIVATE",
        context_elapsed_time=2,
        elapsed_time=6,
        api_requests=[call, call | {"status": 503}],
    )
    second = answer | dict(
        run_index=1,
        elapsed_time=2,
        outcome="token_limit",
        api_requests=[call | {"tokens_cached": None, "cost_usd": None}],
    )
    grades = [
        dict(
            run_index=0,
            scores={"M": 10},
            detail={"M": {"passed": 4, "total": 4, "meaning_total": 5}},
        ),
        dict(run_index=1, scores={}, detail={}),
    ]
    stats = model_stats([([second, answer], grades)], {"rounds": 12})
    assert "PRIVATE" not in json.dumps(stats)
    assert stats["tests"] == {"passed": 4, "total": 4, "attempts": 1}
    assert stats["outcomes"] == {"solved": 1, "token_limit": 1}
    assert stats["verified"] == 2 and stats["fingerprints"] is None
    assert stats["search"]["tools"] == {"other": 2}
    assert stats["median_seconds"] == 6
    code = stats["stages"]["code"]
    assert code["input"] == 22 and code["output"] == 14 and code["reasoning"] == 8
    assert code["cached"] is None and code["usd"] is None
