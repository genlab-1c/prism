"""Паспорта выпусков публикуются из открытых данных без доступа к holdout."""

from tools.release_docs import pages


def test_release_passports_are_current():
    for path, expected in pages():
        assert path.read_text(encoding="utf-8") == expected, (
            "Обновите паспорта через python -m tools.release_docs"
        )


def test_control_example_matches_task():
    import re

    import yaml

    from harness import PRISM

    page = (PRISM / "docs/task-authoring/controls.md").read_text(encoding="utf-8")
    example = re.search(r"```yaml\n(.*?)\n```", page, re.S)
    assert example
    manifest = PRISM / "tasks/prism-1/1.1/P1-1-001_price-list-matching/controls/manifest.yaml"
    assert yaml.safe_load(example[1]) == yaml.safe_load(manifest.read_text(encoding="utf-8"))
