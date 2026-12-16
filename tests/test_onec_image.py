import io
import tarfile
from pathlib import Path

import pytest

from harness.cli import preflight
from harness.execute.onec import image

OLD = "8.3.27.1508"
NEW = "8.5.4.2072"
ID = "sha256:" + "a" * 64


def test_target():
    assert image.target("prism-1.0-0626") == (OLD, f"prism-onec:{OLD}")
    assert image.target("prism-1.1-1226") == (NEW, f"prism-onec:{NEW}")
    assert image.target(version=NEW) == (NEW, f"prism-onec:{NEW}")
    with pytest.raises(ValueError):
        image.target("prism-1.1-1226", NEW)
    with pytest.raises(ValueError):
        image.target(version="latest")


def test_select_dist(tmp_path):
    for version in [OLD, NEW]:
        directory = tmp_path / "1ce-training" / version
        directory.mkdir(parents=True)
        (directory / "setup.run").write_text(version)
    assert image.distribution(tmp_path, OLD).read_text() == OLD
    extra = directory / "extra.run"
    extra.touch()
    with pytest.raises(ValueError, match="несколько"):
        image.distribution(tmp_path, NEW)
    assert image.distribution(tmp_path, NEW, extra) == extra


@pytest.mark.parametrize("count", [0, 1, 2])
def test_archive(tmp_path, count):
    src = tmp_path / "test.tar.gz"
    dest = tmp_path / "setup.run"
    with tarfile.open(src, "w:gz") as archive:
        for i in range(count):
            entry = tarfile.TarInfo(f"sub/../other-{i}.run")
            entry.size = 3
            archive.addfile(entry, io.BytesIO(b"abc"))
    if count == 1:
        image.prepare(src, dest)
        assert dest.read_bytes() == b"abc"
    else:
        with pytest.raises(ValueError):
            image.prepare(src, dest)
    assert not list(tmp_path.glob("other-*"))


@pytest.mark.parametrize("case", ["ok", "existing", "wrong", "race", "mismatch"])
def test_build(tmp_path, monkeypatch, case):
    monkeypatch.setattr(image, "PRISM", tmp_path)
    source = tmp_path / "source.run"
    source.write_text("test")
    tag = f"prism-onec:{NEW}"
    tags = iter([ID if case in {"existing", "mismatch"} else "", ID if case == "race" else ""])
    monkeypatch.setattr(image, "existing", lambda name: next(tags))
    monkeypatch.setattr(
        image.runner, "_platform_build", lambda key: OLD if case in {"wrong", "mismatch"} else NEW
    )
    calls = []

    def docker(cmd, check):
        calls.append(cmd[1])
        if cmd[1] == "build":
            context = Path(cmd[-1])
            assert [f.name for f in context.iterdir()] == ["setup.run"]
            Path(cmd[cmd.index("--iidfile") + 1]).write_text(ID)
        else:
            assert cmd == ["docker", "tag", ID, tag]

    monkeypatch.setattr(image.subprocess, "run", docker)
    if case in {"race", "wrong", "mismatch"}:
        with pytest.raises(ValueError):
            image.build(NEW, tag, source)
    else:
        image.build(NEW, tag, source)
    assert calls == {"existing": [], "mismatch": [], "ok": ["build", "tag"]}.get(case, ["build"])
    assert source.read_text() == "test"


def test_doctor_selected_release(monkeypatch):
    monkeypatch.setattr(preflight, "_keys_section", lambda: ({}, False))
    monkeypatch.setattr(preflight.onec, "available", lambda: True)

    def verify(profile):
        raise ValueError(f"{profile.id}: неверная сборка")

    monkeypatch.setattr(preflight.onec, "verify_platform", verify)
    monkeypatch.setenv("PRISM_CHECK_CONCURRENCY", "7")
    sections, verdict = preflight.doctor_sections("prism-1.1-1226")
    assert verdict["execution"]["validation"] == {"value": 7, "source": "PRISM_CHECK_CONCURRENCY"}
    assert verdict["execution"]["providers"]["naparnik"] == 1
    assert isinstance(verdict["logging"]["writable"], bool)
    assert "score_a" not in verdict
    assert not verdict["score_b"]
    assert sections[1]["items"][-1] == ("fail", "atomic-2: неверная сборка")
