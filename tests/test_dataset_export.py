"""Проверка экспорта полного архива без вызовов моделей."""

from harness import PRISM
from tools.export_dataset import build_rows, check


def test_archive_export():
    raw, sft = build_rows(PRISM / "results")
    check(raw, sft)
    assert (len(raw), len(sft)) == (2275, 490)
    assert {row["id"] for row in sft} <= {row["id"] for row in raw}
