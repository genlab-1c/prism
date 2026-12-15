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
    assert current.prompts.metadata_user.count("{task}") == 1
    files = snapshot([], RELEASE)["generation"]
    assert "generation/prompts/atomic-v2.yaml" in files
    assert "environments/atomic-2.yaml" in files
    assert "generation/prompts/atomic-v1.yaml" not in files
    assert "environments/atomic-1.yaml" not in files


@pytest.mark.parametrize("value", [None, "id: [", "id: wrong", "{unknown}", "{task}{task}"])
def test_invalid_profile(tmp_path, value):
    for relative in (
        f"releases/{RELEASE}.yaml",
        "tasks/prism-1/family.yaml",
        "environments/atomic-2.yaml",
        "generation/prompts/atomic-v2.yaml",
    ):
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(PRISM / relative, path)
    if value is None:
        path.unlink()
    else:
        key = "id: atomic-v2" if value.startswith("id:") else "{task}"
        path.write_text(path.read_text().replace(key, value))
    with pytest.raises(ValueError):
        load_conditions(RELEASE, root=tmp_path)


def test_wrong_build(monkeypatch):
    monkeypatch.setattr(runner, "_inspect_image", lambda tag: "image")
    monkeypatch.setattr(runner, "_platform_build", lambda image: "8.3.27.1509")
    with pytest.raises(ValueError, match=r"1508.*1509"):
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
