"""Дозапись L1 на временных файлах, без вызова моделей и раннеров."""

import json
import os
from concurrent.futures import ThreadPoolExecutor

import pytest

from harness.evaluation import protocol, store

RELEASE = "prism-1.0-0626"


def group(model="a", indices=(0, 1, 2)):
    return dict(
        task_id="A1",
        model_id=model,
        model_name="Model",
        runs=[dict(run_index=i, scores=dict(M=10, P=10, O=6), detail={}) for i in indices],
    )


def result(*groups):
    return dict(
        experiment_id="experiment_A_test",
        release=RELEASE,
        protocol_version="1.4.0",
        constitution_version="1.3.0",
        runner="docker",
        edition="core",
        tasks=list(groups),
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("release", "prism-1.1-1226"),
        ("experiment_id", "other"),
        ("protocol_version", "1.5.0"),
        ("smop_profile", "other"),
        ("scorer", "other"),
        ("constitution_version", "1.4.0"),
        ("runner", "local"),
        ("edition", "other"),
        ("syntax_analyzer", "bsl-ls 1"),
        ("audit", {"accepted_min_o": 7}),
    ],
)
def test_incompatible_partial_preserves_file(tmp_path, field, value):
    path = tmp_path / "score.json"
    old = result(group())
    old[field] = value
    store.save_result(old, path)
    before = path.read_bytes()
    with pytest.raises(ValueError, match="--out"):
        store.save_result(result(group()), path, task_id_set={"A1"})
    assert path.read_bytes() == before


def test_merge_uses_actual_pairs_and_retains_legacy_release(tmp_path):
    path = tmp_path / "score.json"
    old = result(group(), group("b"))
    old.pop("release")
    store.save_result(old, path)
    new = result(group("a", (0, 1, 2, 3)))
    new["tasks"][0]["runs"][0]["scores"]["M"] = 0
    _, kept = store.save_result(new, path, model_names={"Model"})
    assert kept == 1
    assert new == json.loads(path.read_text())
    assert new["tasks"][1] == old["tasks"][1]
    assert len(new["tasks"][0]["runs"]) == 4
    assert new["tasks"][0]["runs"][0]["scores"]["M"] == 0


@pytest.mark.parametrize(
    "groups", [(), (group(indices=(0,)),), (group(), group()), (group(indices=(0, 0)),)]
)
def test_no_loss_or_duplicates(tmp_path, groups):
    path = tmp_path / "score.json"
    store.save_result(result(group()), path)
    before = path.read_bytes()
    with pytest.raises(ValueError):
        store.save_result(result(*groups), path, task_id_set={"A1"})
    assert path.read_bytes() == before


def test_comparison_rebuilt_for_all_groups_using_pinned_gate(tmp_path):
    path = tmp_path / "score.json"
    for model in ("a", "b"):
        data = result(group(model))
        data["audit"] = {"accepted_min_o": 7}
        store.save_result(data, path, task_id_set={"A1"})
    assert {k: v["accepted"] for k, v in json.loads(path.read_text())["comparison"].items()} == {
        "a": 0,
        "b": 0,
    }


@pytest.mark.skipif(os.name != "posix", reason="Блокировка каталога на POSIX")
def test_concurrent_partial_writes(tmp_path):
    path = tmp_path / "score.json"

    def append(i):
        store.save_result(result(group(str(i))), path, task_id_set={"A1"})

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(append, range(8)))
    assert sorted(g["model_id"] for g in json.loads(path.read_text())["tasks"]) == list("01234567")


def test_pinned_packages_cover_every_scored_task(monkeypatch):
    snapshot = dict(
        packages={"A1": {"task": "a"}, "A2": {"task": "b"}},
        scoring={"code": "v"},
        generation={"prompt": "new"},
    )
    monkeypatch.setattr(protocol, "snapshot", lambda *a, **k: snapshot.copy())
    pinned = dict(snapshot, generation={"prompt": "old"}, packages={"A1": {"task": "a"}})
    exp = dict(audit=pinned, task_results=[{"task_id": "A1"}])
    audit = protocol.scoring_snapshot(exp, [], RELEASE, None)
    assert audit["generation"] == pinned["generation"]
    exp["task_results"].append({"task_id": "A2"})
    with pytest.raises(ValueError, match="пакеты"):
        protocol.scoring_snapshot(exp, [], RELEASE, None)
    exp["task_results"].pop()
    pinned["scoring"] = {"code": "other"}
    with pytest.raises(ValueError, match="скорера"):
        protocol.scoring_snapshot(exp, [], RELEASE, None)


@pytest.mark.parametrize("partial", [False, True])
@pytest.mark.parametrize("new_hash", ["different", None])
def test_answer_identity_preserved(tmp_path, partial, new_hash):
    path = tmp_path / "score.json"
    old = result(group())
    old["tasks"][0]["runs"][1]["response_hash"] = "original"
    store.save_result(old, path)
    before = path.read_bytes()
    new = result(group())
    new["tasks"][0]["runs"][1]["response_hash"] = new_hash
    with pytest.raises(ValueError, match="ответ"):
        store.save_result(new, path, task_id_set={"A1"} if partial else None)
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "incoming",
    [
        result(group()),
        result(group(), group("b", (0, 1))),
        dict(result(group(), group("b")), experiment_id="other"),
        dict(result(group(), group("b")), release="other"),
    ],
)
def test_full_rescore_cannot_drop_or_replace_inputs(tmp_path, incoming):
    path = tmp_path / "score.json"
    store.save_result(result(group(), group("b")), path)
    before = path.read_bytes()
    with pytest.raises(ValueError, match="--out"):
        store.save_result(incoming, path)
    assert path.read_bytes() == before


def test_full_rescore_can_change_rules(tmp_path):
    path = tmp_path / "score.json"
    store.save_result(result(group()), path)
    updated = result(group())
    updated["protocol_version"] = "1.5.0"
    updated["tasks"][0]["runs"][1]["scores"]["O"] = 4
    assert store.save_result(updated, path) == (path, None)
    assert json.loads(path.read_text()) == updated


def test_mixed_split_rejected_before_write(tmp_path):
    path = tmp_path / "score.json"
    data = result(group())
    data["audit"] = dict(split="all", accepted_min_o=6)
    with pytest.raises(ValueError, match="split"):
        store.save_result(data, path)
    assert not path.exists()


def test_failed_serialization_preserves_file_and_input(tmp_path):
    path = tmp_path / "score.json"
    store.save_result(result(group()), path)
    before = path.read_bytes()
    incoming = result(group("b"))
    incoming["bad"] = object()
    with pytest.raises(TypeError):
        store.save_result(incoming, path, task_id_set={"A1"})
    assert incoming["tasks"] == [group("b")]
    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]


def _append_model(path, model):
    store.save_result(result(group(model)), path, task_id_set={"A1"})


@pytest.mark.skipif(os.name != "posix", reason="Межпроцессная блокировка каталога на POSIX")
def test_concurrent_processes_keep_all_models(tmp_path):
    from concurrent.futures import ProcessPoolExecutor
    from multiprocessing import get_context

    path = tmp_path / "score.json"
    models = [str(i) for i in range(12)]
    with ProcessPoolExecutor(4, mp_context=get_context("spawn")) as pool:
        list(pool.map(_append_model, [path] * len(models), models))
    assert sorted(g["model_id"] for g in json.loads(path.read_text())["tasks"]) == sorted(models)


def test_partial_migration_prefers_new_location_after_first_write(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PRISM", tmp_path)
    root = tmp_path / "results" / "auto"
    root.mkdir(parents=True)
    old = root / "experiment_A_test_auto_l1.json"
    old.write_text(json.dumps(result(group("a"))))
    before = old.read_bytes()
    for count, model in enumerate(("b", "c"), 1):
        path, kept = store.save_result(result(group(model)), task_id_set={"A1"})
        assert kept == count
        assert path == root / RELEASE / old.name
    assert old.read_bytes() == before
    assert [g["model_id"] for g in json.loads(path.read_text())["tasks"]] == ["a", "b", "c"]


@pytest.mark.parametrize("refusal_first", [False, True])
def test_refusals_do_not_erase_platform_evidence(tmp_path, refusal_first):
    path = tmp_path / "score.json"
    measured = result(group())
    env = {"profile": "atomic-2", "build": "8.5.4.2072", "image_id": "original"}
    measured["execution_environment"] = env
    refusal = result(group("b"))
    refusal["execution_environment"] = {"profile": "atomic-2"}
    for r in refusal["tasks"][0]["runs"]:
        r.update(outcome="refused", scores=dict.fromkeys("SMOPQ"))
    batches = [measured, refusal]
    for batch in reversed(batches) if refusal_first else batches:
        store.save_result(batch, path, task_id_set={"A1"})
    saved = json.loads(path.read_bytes())
    assert len(saved["tasks"]) == 2 and saved["execution_environment"] == env
    changed = result(group("c"))
    changed["execution_environment"] = dict(env, image_id="different")
    with pytest.raises(ValueError, match="execution_environment"):
        store.save_result(changed, path, task_id_set={"A1"})
    assert saved == json.loads(path.read_bytes())


def test_same_code_cannot_replace_another_trial(tmp_path):
    path = tmp_path / "score.json"
    old = result(group())
    old["tasks"][0]["runs"][0].update(response_hash="same", trial_sha256="original")
    store.save_result(old, path)
    new = result(group())
    new["tasks"][0]["runs"][0].update(response_hash="same", trial_sha256="changed")
    with pytest.raises(ValueError, match="испытания"):
        store.save_result(new, path)
    assert json.loads(path.read_bytes()) == old
