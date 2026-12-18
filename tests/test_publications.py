"""Проверка R4 на временном хранилище, без сети и закрытых пакетов."""

from types import SimpleNamespace

import pytest

from harness.experiments import registry
from harness.experiments.revisions import digest
from harness.generate.hashing import compute_hash
from harness.report import leaderboard_md, publications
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
