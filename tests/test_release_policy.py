"""Регрессии выбора банка и совместимости экспериментов."""

from shutil import copytree
from types import SimpleNamespace

import pytest
import yaml

from harness import PRISM
from harness.bank import releases
from harness.bank.tasks import load_tasks
from harness.cli import main
from harness.evaluation import orchestrate
from harness.evaluation.protocol import snapshot
from harness.score.metrics import evaluation_for
from tools.check_holdout import check


def test_default_does_not_relabel_old_results(monkeypatch):
    legacy = releases.defaults().legacy_release
    current = "prism-1.1-1226"
    monkeypatch.setattr(
        releases,
        "defaults",
        lambda *args: releases.ReleaseDefaults(default_release=current, legacy_release=legacy),
    )
    assert orchestrate.release_of({"category": "B"}) == legacy
    assert {t.id for t in load_tasks()} == {t.id for t in load_tasks(release=current)}
    assert snapshot(load_tasks(), None)["accepted_min_o"] == 6
    assert not snapshot(load_tasks(release=legacy), legacy)


def test_manifest_category(monkeypatch):
    from harness.cli.commands import generation

    monkeypatch.setattr(generation, "cmd_generate", lambda args: args.category)
    args = ["generate", "--release", "prism-1.1-1226", "--mock", "stub"]
    assert main(args) == main([*args, "--category", "B"]) == "B"
    with pytest.raises(SystemExit):
        main([*args, "--category", "A"])


def test_both_search_budgets_are_explicit():
    for release, rounds, structures, unique in (
        ("prism-1.0-0626", 8, 5, False),
        ("prism-1.1-1226", 12, 10, True),
    ):
        spec = releases.manifest(PRISM, release)
        assert releases.context_profile(PRISM, spec["generation"]).limits.model_dump() == dict(
            rounds=rounds,
            structures=structures,
            unique_structures=unique,
            temperature=0.0,
            max_tokens=8192 if unique else 4096,
        )


def test_guard_and_protocol_use_new_manifest(tmp_path, monkeypatch):
    from harness.evaluation import protocol

    monkeypatch.setattr(protocol, "PRISM", tmp_path)
    monkeypatch.setenv("PRISM_HOLDOUT_ROOT", "")
    copytree(PRISM / "metrics", tmp_path / "metrics")
    copytree(PRISM / "generation/context", tmp_path / "generation/context")
    (tmp_path / "releases").mkdir()
    family = tmp_path / "tasks/prism-9"
    family.mkdir(parents=True)
    family_data = yaml.safe_load((PRISM / "tasks/prism-1/family.yaml").read_text())
    family_data.update(id="prism-9", paradigm="component", title="PRISM-9")
    (family / "family.yaml").write_text(yaml.safe_dump(family_data))
    paths = []
    for version in ("9.0", "9.1"):
        release = "trial-" + version
        folder = family / version / "example"
        folder.mkdir(parents=True)
        task_id = "P9-" + version[-1] + "-001"
        (folder / "task.yaml").write_text("id: " + task_id)
        paths.append(folder / "task.yaml")
        data = releases.manifest(PRISM, "prism-1.0-0626")
        data["evaluation"]["audit"] = True
        data.update(
            id=release,
            version=version,
            family="prism-9",
            tasks=[str(folder.relative_to(tmp_path))],
        )
        (tmp_path / "releases" / f"{release}.yaml").write_text(yaml.safe_dump(data))
        audit = snapshot([SimpleNamespace(id=task_id, dir=folder)], release)
        assert audit["accepted_min_o"] == 6
    extra = family / "9.0/unknown/task.yaml"
    extra.parent.mkdir()
    extra.write_text("id: unregistered")
    assert check(tmp_path, paths + [extra]) == [extra.relative_to(tmp_path)]


@pytest.mark.parametrize("release", ["prism-1.0-0626", "prism-1.1-1226"])
def test_scoring_versions_match_current_metrics(release):

    constitution, protocol = evaluation_for(release)
    assert protocol.version == {"prism-1.0-0626": "1.4.0", "prism-1.1-1226": "1.5.0"}[release]
    assert constitution.version == {"prism-1.0-0626": "1.3.0", "prism-1.1-1226": "1.4.0"}[release]


@pytest.mark.parametrize("key", ["protocol_version", "constitution_version"])
@pytest.mark.parametrize("expected", [None, "9.9.9"])
def test_incompatible_versions_stop_before_execution(key, expected, tmp_path, monkeypatch):
    from harness.evaluation import check

    release = "prism-1.1-1226"
    spec = releases.manifest(PRISM, release)
    if expected is None:
        del spec["evaluation"][key]
    else:
        spec["evaluation"][key] = expected

    def load_manifest(root, selected):
        assert selected == release
        return spec

    monkeypatch.setattr(releases, "manifest", load_manifest)
    monkeypatch.setattr(check, "_check_canonicals", lambda *a: pytest.fail("Запуск эталонов"))
    monkeypatch.setattr(orchestrate, "load_tasks", lambda **kw: pytest.fail("Загрузка задач"))
    sections, ok = check.run_checks(release=release)
    assert not ok and key in sections[0]["items"][0][1]
    path = tmp_path / "experiment.json"
    path.write_text('{"release":"prism-1.1-1226","task_results":[]}')
    with pytest.raises(ValueError, match=key) as error:
        orchestrate.run(path, "core", None)
    assert release in str(error.value)
    if expected:
        assert expected in str(error.value) and "metrics/" in str(error.value)


def test_old_experiment_uses_legacy_versions(tmp_path, monkeypatch):
    legacy = releases.defaults().legacy_release
    monkeypatch.setattr(
        releases,
        "defaults",
        lambda: releases.ReleaseDefaults(default_release="other", legacy_release=legacy),
    )
    spec = releases.manifest(PRISM, legacy)
    spec["evaluation"]["protocol_version"] = "9.9.9"
    monkeypatch.setattr(releases, "manifest", lambda root, selected: spec)
    path = tmp_path / "experiment_A_old.json"
    path.write_text('{"category":"A","task_results":[]}')
    with pytest.raises(ValueError, match=legacy):
        orchestrate.run(path, "core", None)


def test_snapshot_tracks_bank_and_domain_loaders():
    import hashlib

    audit = snapshot([], "prism-1.1-1226")
    common = {
        "harness/bank/tasks.py",
        "harness/bank/task_yaml.py",
        "harness/schemas/tasks.py",
        "harness/schemas/generation.py",
        "harness/schemas/profiles.py",
        "harness/bank/tags.py",
        "harness/bank/releases.py",
        "harness/schemas/releases.py",
        "harness/bank/holdout.py",
        "harness/utils/yaml.py",
        "harness/generate/config.py",
    }
    for stage in ("generation", "scoring"):
        hashes = audit[stage]
        for name in common:
            assert hashes[name] == hashlib.sha256((PRISM / name).read_bytes()).hexdigest()
        assert "harness/loaders.py" not in hashes
    assert "harness/score/metrics.py" in audit["scoring"]
