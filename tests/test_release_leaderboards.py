"""Лидерборды на синтетических оценках, без раннеров и сетевых вызовов."""

import json

import pytest

from harness.bank.holdout import SPLITS
from harness.evaluation import store
from harness.evaluation.results import auto_path, latest_auto
from harness.report import leaderboard_md as boards


def sample(release="new", model="model"):
    return dict(
        experiment_id="experiment_B_001",
        release=release,
        tasks=[
            dict(
                task_id="B1",
                model_id=model,
                runs=[
                    dict(run_index=i, scores=dict(S=10, M=10, O=None, P=10, Q=value))
                    for i, value in enumerate([8, 9, 10])
                ],
            )
        ],
    )


def test_partial_migrates_flat_without_rewriting_source(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PRISM", tmp_path)
    root = tmp_path / "results" / "auto"
    root.mkdir(parents=True)
    old = root / "experiment_B_001_auto_l1.json"
    old.write_text(json.dumps(sample()))
    new, kept = store.save_result(sample(model="next"), model_names=["next"])
    assert kept == 1
    assert new == root / "new" / old.name
    assert len(json.loads(new.read_text())["tasks"]) == 2
    assert len(json.loads(old.read_text())["tasks"]) == 1
    old.touch()
    assert latest_auto(root, "B", "new", "legacy") == new
    assert latest_auto(root, "B", "legacy", "legacy") is None


def test_platform_table_counts_three_attempts_and_missing_axis():
    data = sample()
    data["tasks"].append(dict(task_id="B2", model_id="other", runs=data["tasks"][0]["runs"][:1]))
    page = boards.render_platform(dict(title="Bank", status="draft"), data)
    assert "| model | 1 | 3/3 (100%) | 1/1 | 1.33 | 10.00 | 10.00 | — | 10.00 | 9.00 |" in page
    assert "| other | 1 | 1/1 (100%) | — | — |" in page


@pytest.mark.parametrize("split", [s for s in SPLITS if s != "open"])
def test_private_record_cannot_replace_open_page(tmp_path, monkeypatch, split):
    monkeypatch.setattr(boards, "AUTO", tmp_path)
    key = "prism-1.1-1226"
    path = auto_path(tmp_path, key, "experiment_B_001")
    path.parent.mkdir()
    path.write_text(json.dumps(dict(sample(key), audit={"split": split})))
    with pytest.raises(ValueError, match="split"):
        boards.write(key)


@pytest.mark.parametrize("release,experiment", [("../private", "x"), ("release", "../file")])
def test_score_path_is_local(tmp_path, release, experiment):
    with pytest.raises(ValueError):
        auto_path(tmp_path, release, experiment)


def test_published_pilot_wins_over_partial_run(tmp_path, monkeypatch):
    key = "prism-1.1-1226"
    pilot = (boards.AUTO / key / "pilot_summary.json").read_text(encoding="utf-8")
    manifest = boards.releases.manifest(boards.PRISM, key)
    monkeypatch.setattr(boards, "PRISM", tmp_path)
    monkeypatch.setattr(boards, "AUTO", tmp_path / "auto")
    monkeypatch.setattr(boards.releases, "manifest", lambda root, release: manifest)
    folder = boards.AUTO / key
    folder.mkdir(parents=True)
    (folder / "pilot_summary.json").write_text(pilot, encoding="utf-8")
    auto_path(boards.AUTO, key, "experiment_B_001").write_text(json.dumps(sample(key)))
    [path] = boards.write(key)
    page = path.read_text(encoding="utf-8")
    assert "Задач — 20 · моделей — 5 · генераций — 191 · токенов — 3 714 904" in page
    for model, rate in [
        ("Amazon Ergo 1.0", "26/31 (83,9%)"),
        ("Gemini 3.8 Flash", "28/40 (70%)"),
        ("GLM 5.3 Flash", "21/40 (52,5%)"),
        ("DeepSeek V4-Flash", "8/40 (20%)"),
        ("GPT-OSS 120B", "0/40 (0%)"),
    ]:
        assert f"| {model} | 20 | {rate} |" in page


def test_pilot_coverage_and_invalid_summary():
    key = "prism-1.1-1226"
    data = json.loads((boards.AUTO / key / "pilot_summary.json").read_text(encoding="utf-8"))
    manifest = boards.releases.manifest(boards.PRISM, key)
    page = boards.render_pilot(manifest, data)
    assert "| 9.07 | 116/122 |" in page
    assert "| 3.10 | 84/158 |" in page
    data["models"][0]["passed"] = 32
    with pytest.raises(ValueError, match="показатели"):
        boards.render_pilot(manifest, data)


def test_docs_single_and_all_are_exclusive():
    with pytest.raises(ValueError, match="выпуск"):
        boards.write("prism-1.0-0626", all_releases=True)


def test_repeatable_build_uses_one_source_per_category(tmp_path, monkeypatch):
    from shutil import copyfile

    key = "prism-1.0-0626"
    template = tmp_path / "docs" / "leaderboards" / f"{key}.md"
    template.parent.mkdir(parents=True)
    copyfile(boards.PRISM / "docs" / "leaderboards" / template.name, template)
    copyfile(boards.PRISM / "README.md", tmp_path / "README.md")
    sources = {cat: boards._load(cat) for cat in "AB"}
    calls = []

    def load(cat):
        calls.append(cat)
        return sources[cat]

    monkeypatch.setattr(boards, "_load", load)
    monkeypatch.setattr(boards, "PRISM", tmp_path)
    monkeypatch.setattr(boards, "AUTO", tmp_path / "results" / "auto")
    monkeypatch.setattr(boards, "render_badges", lambda results: "badges")
    monkeypatch.setattr(boards, "_dimension_tags", lambda dimension: [])
    files = boards._write_legacy(key)
    assert calls == ["A", "B"]
    assert files[-1] == boards.AUTO / key / "site_data.json"
    first = [f.read_bytes() for f in files]
    boards._write_legacy(key)
    assert first == [f.read_bytes() for f in files]
