"""Проверки разделения без доступа к настоящему закрытому банку."""

import json
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from shutil import copytree

import pytest
import yaml

from harness import PRISM
from harness.bank import holdout, releases
from harness.bank.tasks import load_tasks
from harness.execute import measure_cache

RELEASE = "prism-1.1-1226"


def _bank(base, names, **more):
    (base / "releases").mkdir(parents=True)
    spec = {"id": RELEASE, "tasks": []}
    if "holdout" in more:
        copytree(PRISM / "metrics", base / "metrics")
        family = base / "tasks/prism-1"
        family.mkdir(parents=True)
        (family / "family.yaml").write_bytes((PRISM / "tasks/prism-1/family.yaml").read_bytes())
        # Не требуется манифест ещё не опубликованного выпуска.
        spec = releases.manifest(PRISM, "prism-1.0-0626")
        spec.update(id=RELEASE, version="1.1", status="draft", opened_at=None, closed_at=None)
        spec["evaluation"]["audit"] = True
        spec.update(tasks=[], **more)
        spec.setdefault("open_target", len(names))
        spec["holdout"].setdefault("target", spec["holdout"]["count"])
    for name in names:
        folder = base / "tasks/prism-1/1.1" / name
        folder.mkdir(parents=True)
        task = dict(id=name, name=name, category="B", difficulty="hard", prompt=f"prompt {name}")
        (folder / "task.yaml").write_text(yaml.safe_dump(task))
        for filename in ("canonical.bsl", "config_spec.yaml", "fixtures.yaml", "tests.bsl"):
            (folder / filename).write_text(name)
        spec["tasks"].append(str(folder.relative_to(base)))
    (base / "releases" / f"{RELEASE}.yaml").write_text(yaml.safe_dump(spec))
    return base


@pytest.fixture
def banks(tmp_path, monkeypatch):
    public = _bank(tmp_path / "open", ["shown"], open_target=1, holdout={"count": 1, "target": 1})
    private = _bank(tmp_path / "private", ["private_sample"])
    monkeypatch.setenv("PRISM_HOLDOUT_ROOT", str(private))
    return public, private


def test_open_only_clone(tmp_path, monkeypatch):
    monkeypatch.setenv("PRISM_HOLDOUT_ROOT", "")
    public = _bank(tmp_path, ["visible"], holdout={"count": 1})
    assert [t.id for t in load_tasks(public, release=RELEASE)] == ["visible"]
    for split in ("all", "holdout"):
        with pytest.raises(ValueError, match="PRISM_HOLDOUT_ROOT"):
            load_tasks(public, release=RELEASE, split=split)


def test_freeze_and_verify(banks):
    public, private = banks
    assert [t.id for t in load_tasks(public, release=RELEASE, split="all")] == [
        "shown",
        "private_sample",
    ]
    assert [t.id for t in load_tasks(public, release=RELEASE, split="holdout")] == [
        "private_sample"
    ]
    digest = holdout.freeze(RELEASE, public)
    assert len(digest) == 64 and digest == holdout.freeze(RELEASE, public)
    published = yaml.safe_load((public / "releases" / f"{RELEASE}.yaml").read_text())
    assert published["tasks"] == ["tasks/prism-1/1.1/shown"]
    assert published["holdout"] == {"count": 1, "target": 1}
    stamp = published["integrity"]
    assert stamp["revision"] == 1
    assert stamp["algorithm"] == "sha256"
    assert stamp["holdout_digest"] == digest
    assert stamp["open_digest"] != digest
    assert stamp["frozen_at"].endswith("Z")
    assert "private_sample" not in json.dumps(list(published.values()))
    (private / "tasks/prism-1/1.1/private_sample/tests.bsl").write_text("another test")
    with pytest.raises(ValueError, match="контрольная сумма"):
        load_tasks(public, release=RELEASE, split="all")
    assert len(load_tasks(public, release=RELEASE)) == 1


def test_wrong_roots_duplicates_and_count(banks, monkeypatch):
    public, private = banks
    spec = private / "releases" / f"{RELEASE}.yaml"
    original = spec.read_text()
    spec.write_text(yaml.safe_dump(dict(id=RELEASE, tasks=[])))
    with pytest.raises(ValueError, match="Размер"):
        load_tasks(public, release=RELEASE, split="all")
    spec.write_text(original)
    task = private / "tasks/prism-1/1.1/private_sample/task.yaml"
    task.write_text(task.read_text().replace("private_sample", "shown"))
    with pytest.raises(ValueError, match="Повтор"):
        load_tasks(public, release=RELEASE, split="holdout")
    monkeypatch.setenv("PRISM_HOLDOUT_ROOT", str(public / "tasks"))
    with pytest.raises(ValueError, match="вне проекта"):
        load_tasks(public, release=RELEASE, split="all")
    with pytest.raises(ValueError):
        load_tasks(public, release="../other")


def test_storage_and_cache_isolation(banks):
    public, private = banks
    cache = measure_cache.CACHE_DIR
    for split in ("holdout", "all"):
        with holdout.session(split):
            assert holdout.storage() == private / "runs" / split
            assert measure_cache.CACHE_DIR.is_relative_to(holdout.storage())
            with pytest.raises(ValueError):
                holdout.inside(holdout.storage(), public / "report.json")
            with pytest.raises(ValueError):
                holdout.check_record({})
        assert measure_cache.CACHE_DIR == cache
        with pytest.raises(ValueError):
            holdout.check_record({"audit": {"split": split}})


def test_explicit_release_and_split_required(banks):
    public, _ = banks
    for release in (None, ""):
        with pytest.raises(ValueError, match="--release"):
            load_tasks(public, release=release, split="all")
    with pytest.raises(ValueError, match="раздел"):
        load_tasks(public, release=RELEASE, split="unknown")


def test_incomplete_release_never_creates_salt(banks):
    public, private = banks
    path = public / "releases" / f"{RELEASE}.yaml"
    spec = yaml.safe_load(path.read_text())
    spec["open_target"] += 1
    path.write_text(yaml.safe_dump(spec))
    before = path.read_bytes()
    with pytest.raises(ValueError, match="не полный"):
        holdout.freeze(RELEASE, public)
    assert path.read_bytes() == before
    assert not (private / ".secrets").exists()


def test_missing_salt_is_not_regenerated(banks):
    public, private = banks
    holdout.freeze(RELEASE, public)
    key = private / ".secrets" / RELEASE
    assert key.stat().st_mode & 0o077 == 0
    key.unlink()
    with pytest.raises(ValueError, match="соль"):
        holdout.freeze(RELEASE, public)
    assert not key.exists()


def test_worker_split_and_restore_after_failure(banks):
    _, private = banks
    previous = measure_cache.CACHE_DIR, measure_cache.BUNDLE, tempfile.tempdir
    with pytest.raises(RuntimeError, match="отмена"):
        with holdout.session("all"):
            base = private / "runs/all"
            with ThreadPoolExecutor(max_workers=1) as pool:
                assert pool.submit(holdout.storage).result() == base
                assert pool.submit(holdout.current).result() == "all"
            assert measure_cache.BUNDLE == base / "results/artifacts.jsonl.gz"
            assert Path(tempfile.gettempdir()) == base / "work"
            with pytest.raises(ValueError, match="сменить раздел"), holdout.session("open"):
                pytest.fail("Переход в публичный раздел")
            raise RuntimeError("отмена")
    assert holdout.current() == "open"
    assert (measure_cache.CACHE_DIR, measure_cache.BUNDLE, tempfile.tempdir) == previous


@pytest.mark.parametrize("relative", ["runs/all", "runs/all/results", "runs/all/work"])
def test_split_storage_rejects_aliases(banks, relative):
    _, private = banks
    link = private / relative
    link.parent.mkdir(parents=True, exist_ok=True)
    other = private / "runs/holdout"
    other.mkdir()
    link.symlink_to(other, target_is_directory=True)
    with pytest.raises(ValueError), holdout.session("all"):
        pytest.fail("Хранилища разделов совпали")
    assert holdout.current() == "open"
    assert not list(other.iterdir())


def test_private_manifest_cannot_override_public_settings(banks):
    public, private = banks
    path = private / "releases" / f"{RELEASE}.yaml"
    spec = yaml.safe_load(path.read_text())
    spec["evaluation"] = {"protocol_version": "9.0.0"}
    path.write_text(yaml.safe_dump(spec))
    with pytest.raises(ValueError, match="evaluation"):
        load_tasks(public, release=RELEASE, split="all")


def test_symlink_in_package_rejected_before_freeze(banks):
    public, private = banks
    link = private / "tasks/prism-1/1.1/private_sample/copy.yaml"
    link.symlink_to(public / "releases" / f"{RELEASE}.yaml")
    with pytest.raises(ValueError, match="Ссылка"):
        holdout.freeze(RELEASE, public)
    assert not (private / ".secrets").exists()


def test_public_verification_without_private_files(banks, monkeypatch):
    public, _ = banks
    manifest = public / "releases" / f"{RELEASE}.yaml"
    original = b"# keep this comment\n" + manifest.read_bytes()
    manifest.write_bytes(original)
    holdout.freeze(RELEASE, public)
    frozen = manifest.read_bytes()
    assert frozen.startswith(original)
    holdout.freeze(RELEASE, public)
    assert manifest.read_bytes() == frozen
    monkeypatch.delenv("PRISM_HOLDOUT_ROOT")
    assert len(load_tasks(public, release=RELEASE)) == 1
    path = public / "tasks/prism-1/1.1/shown/task.yaml"
    path.write_text(path.read_text().replace("prompt shown", "new prompt"))
    with pytest.raises(ValueError, match="контрольная сумма открытых"):
        load_tasks(public, release=RELEASE)


@pytest.mark.parametrize(
    "section,key,value",
    [
        ("integrity", "revision", 2),
        ("integrity", "frozen_at", "2020-01-01T10:00:00Z"),
        ("integrity", "open_digest", "0" * 64),
        ("integrity", "holdout_digest", "0" * 64),
        ("evaluation", "protocol_version", "9.0.0"),
    ],
)
def test_freeze_cannot_overwrite_changed_conditions(banks, section, key, value):
    public, _ = banks
    holdout.freeze(RELEASE, public)
    path = public / "releases" / f"{RELEASE}.yaml"
    data = yaml.safe_load(path.read_text())
    data[section][key] = value
    path.write_text(yaml.safe_dump(data))
    before = path.read_bytes()
    with pytest.raises(ValueError, match="контрольная сумма"):
        holdout.freeze(RELEASE, public)
    assert path.read_bytes() == before


def test_removing_integrity_does_not_allow_refreeze(banks):
    public, private = banks
    path = public / "releases" / f"{RELEASE}.yaml"
    before = path.read_bytes()
    holdout.freeze(RELEASE, public)
    salt = private / ".secrets" / RELEASE
    key = salt.read_bytes()
    path.write_bytes(before)
    with pytest.raises(ValueError, match="Соль уже существует"):
        holdout.freeze(RELEASE, public)
    assert salt.read_bytes() == key
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "field,value",
    [
        ("revision", 0),
        ("revision", True),
        ("algorithm", "sha1"),
        ("frozen_at", "2026-02-30T12:00:00Z"),
        ("frozen_at", "2026-12-01"),
        ("open_digest", "bad"),
        ("holdout_digest", "f" * 63),
    ],
)
def test_invalid_integrity_fields(banks, field, value):
    public, _ = banks
    holdout.freeze(RELEASE, public)
    path = public / "releases" / f"{RELEASE}.yaml"
    data = yaml.safe_load(path.read_text())
    data["integrity"][field] = value
    path.write_text(yaml.safe_dump(data))
    with pytest.raises(ValueError, match="integrity"):
        releases.manifest(public, RELEASE)


def test_digest_reproducible_after_disclosure(banks):
    import hashlib

    public, private = banks
    digest = holdout.freeze(RELEASE, public)
    salt = (private / ".secrets" / RELEASE).read_bytes()
    package = private / "tasks/prism-1/1.1/private_sample"
    files = {
        file.relative_to(private).as_posix(): hashlib.sha256(file.read_bytes()).hexdigest()
        for file in package.iterdir()
    }
    encoded = json.dumps(["holdout", RELEASE, files], sort_keys=True, separators=(",", ":"))
    assert hashlib.sha256(salt + encoded.encode("ascii")).hexdigest() == digest
    (package / "notes.md").write_text("Примечание")
    assert holdout.freeze(RELEASE, public) == digest
    (package / "added.yaml").write_text("new: true")
    with pytest.raises(ValueError, match="контрольная сумма holdout"):
        holdout.freeze(RELEASE, public)


def test_integrity_requires_complete_bank(banks):
    public, _ = banks
    holdout.freeze(RELEASE, public)
    path = public / "releases" / f"{RELEASE}.yaml"
    spec = yaml.safe_load(path.read_text())
    spec["open_target"] += 1
    path.write_text(yaml.safe_dump(spec))
    with pytest.raises(ValueError, match="неполный выпуск"):
        releases.manifest(public, RELEASE)
