"""Паспорта выпусков публикуются из открытых данных без доступа к holdout."""

from tools.release_docs import pages


def test_release_passports_are_current():
    for path, expected in pages():
        assert path.read_text(encoding="utf-8") == expected, (
            "Обновите паспорта через python -m tools.release_docs"
        )
