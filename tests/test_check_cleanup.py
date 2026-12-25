"""Жизненный цикл временных данных проверки эталонов."""

import pytest

from harness.evaluation import check


@pytest.mark.parametrize("fail", [False, True])
def test_canonical_workdir_removed(monkeypatch, tmp_path, fail):
    monkeypatch.setattr(check.tempfile, "tempdir", str(tmp_path))

    def run(selected, proto, work, progress, workers):
        assert work.parent == tmp_path
        (work / "ib").mkdir()
        (work / "ib" / "data").write_bytes(b"fixture")
        if fail:
            raise RuntimeError("interrupted")
        return {"items": []}

    monkeypatch.setattr(check, "_run_canonicals", run)
    if fail:
        with pytest.raises(RuntimeError, match="interrupted"):
            check._check_canonicals([], None)
    else:
        assert check._check_canonicals([], None) == {"items": []}
    assert not list(tmp_path.iterdir())
