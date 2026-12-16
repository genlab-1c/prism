"""Регрессии условий генерации и оценки двух выпусков."""

import shutil

import pytest

from harness import PRISM
from harness.bank.conditions import load_conditions
from harness.evaluation.protocol import snapshot
from harness.execute.onec import perf_run, runner

RELEASE = "prism-1.1-1226"


def test_original_prompt_bytes():
    # До переноса в профили, включая переводы строк и шаблоны из loader.py.
    old = load_conditions("prism-1.0-0626")
    assert old.environment.platform.build == "8.3.27.1508"
    assert (
        old.snapshot("A")["system_sha256"]
        == "3a71ec49f11a0c8f328dd1d5e00f8feaa8dec90b718d843250003f8deb2d354e"
    )
    b = old.snapshot("B")
    assert b["system_sha256"] == "fa78c66dfb037dcae1636422a531359509c1db77f4a678ceabd86657dcae867d"
    assert (
        b["metadata_search_sha256"]
        == "59f509aac9b4123d51270dd02271cf11f2c8720acc8977badf63969a5dee7227"
    )
    assert (
        b["metadata_user_sha256"]
        == "8d6d8bbdbbdac2f7584f0b97d6111b943db486ef93baf9260519a2ba01a5271d"
    )


def test_selected_templates_only(monkeypatch):
    monkeypatch.setattr(runner, "_image_id", lambda: pytest.fail("Docker при планировании"))
    current = load_conditions(RELEASE)
    for text in (current.system["B"], current.search):
        assert current.environment.platform.version in text
        assert "{platform_version}" not in text
    assert current.discovery.metadata_user.count("{task}") == 1
    files = snapshot([], RELEASE)["generation"]
    assert "generation/prompts/code/atomic/2.0.0.yaml" in files
    assert "environments/atomic-2.yaml" in files
    assert "generation/prompts/code/atomic/1.0.0.yaml" not in files
    assert "environments/atomic-1.yaml" not in files


@pytest.fixture
def profile_root(tmp_path):
    for folder in ("releases", "generation", "environments"):
        shutil.copytree(PRISM / folder, tmp_path / folder)
    family = tmp_path / "tasks/prism-1/family.yaml"
    family.parent.mkdir(parents=True)
    shutil.copyfile(PRISM / family.relative_to(tmp_path), family)
    load_conditions(RELEASE, root=tmp_path)
    return tmp_path


@pytest.mark.parametrize("value", [None, "id: [", "id: wrong", "{unknown}", "{task}{task}"])
def test_invalid_profile(profile_root, value):
    path = profile_root / "generation/prompts/discovery/batch/2.0.0.yaml"
    if value is None:
        path.unlink()
    else:
        key = "id: batch" if value.startswith("id:") else "{task}"
        path.write_text(path.read_text().replace(key, value))
    with pytest.raises(ValueError):
        load_conditions(RELEASE, root=profile_root)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("profile: batch", "profile: sequential"),
        ('  version: "2.0.0"', '  version: "3.0.0"'),
        ('version: "2.0.0"', 'version: "1.0.0"'),
        ("rounds: 12", 'rounds: "12"'),
        ("structures: 10", "structures: 0"),
        ("unique_structures: true", "unique_structures: 1"),
        ("unique_structures: true", "unique_structures: false"),
    ],
)
def test_reject_incompatible_search(profile_root, key, value):
    path = profile_root / "generation/context/metadata-discovery/2.0.0.yaml"
    path.write_text(path.read_text().replace(key, value, 1))
    with pytest.raises(ValueError):
        load_conditions(RELEASE, root=profile_root)


def test_wrong_params_version(profile_root):
    from harness.generate.config import load_generation

    path = profile_root / "generation/params/atomic/2.0.0.yaml"
    path.write_text(path.read_text().replace("2.0.0", "1.0.0"))
    with pytest.raises(ValueError, match="версия профиля"):
        load_generation(profile_root)


def test_split_preserves_request_text():
    b = load_conditions(RELEASE).snapshot("B")
    assert b["system_sha256"] == "b43e6409d8ed1b844a9c0ea588202f14f87af1b4b9295885310100f52ecb4d8e"
    assert (
        b["metadata_search_sha256"]
        == "747c7ab7c931cb2cd52a7141f0937232f108ec8ecdf1df5e6b455fea11b5d6bd"
    )
    assert (
        b["metadata_user_sha256"]
        == "2dc1bdb81ed46cee0abc52d6dbfd6c69aefe8875069faa0477204899d591f069"
    )


def test_wrong_build(monkeypatch):
    monkeypatch.setattr(runner, "_inspect_image", lambda tag: "image")
    monkeypatch.setattr(runner, "_platform_build", lambda image: "8.3.27.1509")
    with pytest.raises(ValueError, match=r"2072.*1509"):
        runner.verify_platform(load_conditions(RELEASE).environment)


def test_image_changes_both_cache_keys(monkeypatch):
    task = PRISM / "tasks/prism-1/1.0/category_b/B1_stock_balances"

    def keys(image):
        monkeypatch.setattr(runner, "_image_id", lambda: image)
        return runner._run_key("код", task, "Ф"), perf_run._perf_key(
            "код", task, {"grow": {}}, 2, "Ф"
        )

    first, second = keys("one"), keys("two")
    assert all(first + second)
    assert first[0] != second[0] and first[1] != second[1]


def test_profile_scope_for_worker_and_version_switch(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    from harness.execute import bsl_ls
    from harness.execute import runner as os_runner
    from harness.execute.environment import activate, current, in_worker

    old = load_conditions("prism-1.0-0626").environment
    new = load_conditions(RELEASE).environment
    assert old.diagnostics == {"A", "B"}
    assert not new.diagnostics and not new.tools.onescript
    new.platform.image = "prism-onec:next"
    new.platform.version = "8.5.4"
    new.platform.build = "8.5.4.2072"
    assert old.platform.build == "8.3.27.1508"
    old.tools.onescript.version = "2.1.0"
    old.tools.bsl_ls.version = "0.30.0"
    with activate(old, "old-id"):
        assert os_runner.get_runner("docker").image == "prism-onescript:2.1.0"
        assert bsl_ls.get_analyzer("docker").image == "prism-bsl-ls:0.30.0"
        with activate(new, "next-id"), ThreadPoolExecutor(2) as pool:
            assert runner.image_name() == "prism-onec:next"
            assert (
                list(pool.map(in_worker(lambda _: runner.image_ref()), range(3))) == ["next-id"] * 3
            )
        assert runner.image_ref() == "old-id"
    assert current() is None


def test_l1_versions_and_missing_measurement():
    from types import SimpleNamespace

    from harness.evaluation.orchestrate import Instruments, _score_optimization
    from harness.score.metrics import evaluation_for
    from harness.score.optimization_b_exec import score_o_b_exec

    legacy, old = evaluation_for("prism-1.0-0626")
    current, new = evaluation_for(RELEASE)
    assert (legacy.version, current.version) == ("1.3.0", "1.4.0")
    assert legacy.profile == current.profile == "atomic"
    assert (old.version, old.axes["O"].min_sizes, old.axes["O"].execution_only) == (
        "1.4.0",
        2,
        False,
    )
    assert (new.version, new.axes["O"].min_sizes, new.axes["O"].execution_only) == (
        "1.5.0",
        3,
        True,
    )
    result = score_o_b_exec("", PRISM, {"sizes": [1, 2]}, new, PRISM, [])
    assert result.score is None and "≥3" in result.note
    for applicable, reason in [(False, "no_execution_profile"), (True, "missing_profile")]:
        task = SimpleNamespace(category="B", perf=None, optimization_applicable=applicable)
        score, detail = _score_optimization(task, "", new, PRISM, Instruments())
        assert score is None and detail["unmeasured"] == reason
    files = snapshot([], RELEASE)["scoring"]
    assert "metrics/smop/atomic/l1/1.5.0.yaml" in files
    assert "metrics/smop/atomic/l1/1.4.0.yaml" not in files


def test_release_profiles_do_not_leak():
    from harness.generate.config import load_generation
    from harness.generate.context.registry import strategy_for

    gen = load_generation()
    legacy = "prism-1.0-0626"
    old = load_conditions(legacy)
    new = load_conditions(RELEASE)
    assert old.context.strategy.id == "metadata-discovery-sequential"
    assert new.context.strategy.id == "metadata-discovery-batch"
    assert strategy_for(old.context.strategy)[0] is not strategy_for(new.context.strategy)[0]
    assert new.environment.platform.build == "8.5.4.2072"
    assert old.environment.platform.image == "prism-onec:8.3.27.1508"
    assert gen.profiles[legacy]["runs"] == 1
    assert gen.profiles[RELEASE]["runs"] == 2
    inputs = snapshot([], RELEASE)["generation"]
    assert {path for path in inputs if path.startswith("generation/")} == {
        "generation/context/metadata-discovery/2.0.0.yaml",
        "generation/params/atomic/2.0.0.yaml",
        "generation/prompts/code/atomic/2.0.0.yaml",
        "generation/prompts/discovery/batch/2.0.0.yaml",
    }


def test_independent_discovery_revision(profile_root):
    root = profile_root / "generation"
    release = profile_root / "releases" / f"{RELEASE}.yaml"
    before = load_conditions(RELEASE, profile_root)
    discovery = root / "prompts/discovery/batch/2.0.0.yaml"
    context = root / "context/metadata-discovery/2.0.0.yaml"
    discovery.with_name("2.1.0.yaml").write_text(
        discovery.read_text()
        .replace('version: "2.0.0"', 'version: "2.1.0"', 1)
        .replace("Изучите", "Исследуйте")
    )
    context.with_name("2.1.0.yaml").write_text(
        context.read_text()
        .replace('version: "2.0.0"', 'version: "2.1.0"', 1)
        .replace('profile: batch\n  version: "2.0.0"', 'profile: batch\n  version: "2.1.0"')
    )
    assert load_conditions(RELEASE, profile_root) == before
    release.write_text(
        release.read_text().replace(
            'metadata-discovery, version: "2.0.0"', 'metadata-discovery, version: "2.1.0"'
        )
    )
    after = load_conditions(RELEASE, profile_root)
    assert before.search != after.search
    assert before.system == after.system
    assert before.params == after.params
    assert before.context.strategy == after.context.strategy
