"""Валидация выпусков и независимый выбор редакций правил оценки."""

from shutil import copytree

import pytest
import yaml

from harness import PRISM
from harness.bank import releases
from harness.bank.tasks import Task, load_tasks
from harness.evaluation import protocol
from harness.evaluation.orchestrate import o_correctness_gate
from harness.score.metrics import evaluation_for

OLD = "prism-1.0-0626"
NEW = "prism-1.1-1226"


@pytest.fixture
def bank(tmp_path):
    folder = tmp_path / "releases"
    (folder / "config").mkdir(parents=True)
    (folder / "config/defaults.yaml").write_text(
        yaml.safe_dump(dict(default_release=OLD, legacy_release=OLD))
    )
    for key, version, month in [(OLD, "1.0", "2026-06"), (NEW, "1.1", "2026-12")]:
        data = dict(
            id=key,
            family="prism-1",
            version=version,
            title=key,
            subtitle="Test",
            description="Test",
            month=month,
            status="draft",
            opened_at=None,
            closed_at=None,
            category="B",
            generation=dict(
                prompt_profile="atomic-v2",
                metadata_search=dict(rounds=12, structures=10, unique_structures=True),
            ),
            evaluation=dict(
                environment_profile="atomic-2",
                methodology="SMOP",
                protocol_version="1.4.0",
                constitution_version="1.3.0",
                hidden_tests=True,
                audit=True,
                environments={"B": "1c-enterprise"},
            ),
            open_target=25,
            holdout=dict(count=10, target=10),
            tasks=[f"tasks/prism-1/{version}/{name}" for name in ("first", "second")],
        )
        (folder / f"{key}.yaml").write_text(yaml.safe_dump(data))
    family = tmp_path / "tasks/prism-1"
    family.mkdir(parents=True)
    (family / "family.yaml").write_bytes((PRISM / "tasks/prism-1/family.yaml").read_bytes())
    return tmp_path


def save(bank, data):
    (bank / "releases" / f"{NEW}.yaml").write_text(yaml.safe_dump(data))


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("extra", 1),
        ("id", "other"),
        ("version", 1.1),
        ("family", "../outside"),
        ("month", "2026-13"),
        ("status", "published"),
        ("closed_at", "2026-01-02"),
        ("opened_at", "2026-02-30"),
        ("category", "A"),
        ("generation.metadata_search.rounds", "12"),
        ("generation.metadata_search.structures", 0),
        ("generation.metadata_search.unique_structures", 1),
        ("evaluation.protocol_version", "../1.0"),
        ("evaluation.constitution_version", 1.3),
        ("evaluation.environments.B", "onescript"),
        ("evaluation.audit", False),
        ("evaluation.hidden_tests", "false"),
        ("evaluation.acceptance", {"accepted_min_o": 6}),
        ("holdout.count", 11),
        ("holdout.sha256", "a" * 64),
        ("open_target", 1),
    ],
)
def test_invalid_manifest(bank, key, value):
    data = releases.manifest(bank, NEW)
    parts = key.split(".")
    block = data
    for part in parts[:-1]:
        block = block[part]
    block[parts[-1]] = value
    save(bank, data)
    with pytest.raises(ValueError):
        releases.manifest(bank, NEW)


def test_duplicate_yaml_key_and_package(bank):
    data = releases.manifest(bank, NEW)
    path = bank / "releases" / f"{NEW}.yaml"
    path.write_text(path.read_text() + "status: draft\n")
    with pytest.raises(ValueError, match="Повтор ключа"):
        releases.manifest(bank, NEW)
    data["tasks"].append(data["tasks"][0])
    save(bank, data)
    with pytest.raises(ValueError, match="Повтор пути"):
        releases.manifest(bank, NEW)


def test_registered_and_default_release(bank):
    assert [item["id"] for item in releases.registered(bank)] == [OLD, NEW]
    assert releases.defaults(bank).default_release == OLD
    for name in ("first", "second"):
        package = bank / "tasks/prism-1/1.0" / name
        package.mkdir(parents=True)
        (package / "task.yaml").write_text(
            f"id: {name}\nname: test\ndifficulty: hard\nprompt: test\n"
        )
    tasks = load_tasks(bank)
    assert [task.id for task in tasks] == ["first", "second"]
    assert all(task.category == "B" and task.metadata_search.rounds == 12 for task in tasks)


def test_family_and_defaults(bank):
    path = bank / "tasks/prism-1/family.yaml"
    path.write_text(path.read_text().replace("id: prism-1", "id: prism-2"))
    with pytest.raises(ValueError, match="семейством"):
        releases.manifest(bank, NEW)
    config = bank / "releases/config/defaults.yaml"
    config.write_text(config.read_text().replace(OLD, "unknown"))
    with pytest.raises(ValueError, match="default_release"):
        releases.defaults(bank)


def test_reuse_and_duplicate_ids(bank):
    data = releases.manifest(bank, NEW)
    first, second = "tasks/prism-1/1.0/example", "tasks/prism-1/1.1/other"
    for path in (first, second):
        folder = bank / path
        folder.mkdir(parents=True)
        (folder / "task.yaml").write_text("id: B1\nname: test\ndifficulty: hard\nprompt: test\n")
    data["tasks"] = [first]
    save(bank, data)
    assert load_tasks(bank, release=NEW)[0].id == "B1"
    data["tasks"].append(second)
    save(bank, data)
    with pytest.raises(ValueError, match="Повтор идентификатора"):
        load_tasks(bank, release=NEW)
    for path in ("tasks/prism-2/1.0/example", "tasks/prism-1/1.1/../1.0/example"):
        data["tasks"] = [path]
        save(bank, data)
        with pytest.raises(ValueError, match="путь пакета"):
            load_tasks(bank, release=NEW)


def test_parallel_protocols(bank, monkeypatch):
    copytree(PRISM / "metrics", bank / "metrics")
    monkeypatch.setattr(protocol, "PRISM", bank)
    data = releases.manifest(bank, NEW)
    data["evaluation"]["protocol_version"] = "1.5.0"
    save(bank, data)
    target = bank / "metrics/smop/atomic/l1/1.5.0.yaml"
    target.parent.mkdir(exist_ok=True)
    spec = yaml.safe_load((bank / "metrics/smop/atomic/l1/1.4.0.yaml").read_text())
    target.write_text(yaml.safe_dump(spec))
    with pytest.raises(ValueError, match="1.5.0"):
        evaluation_for(NEW, bank)
    spec["meta"].update(version="1.5.0", scorer="atomic", compatible_constitutions=["1.3.0"])
    spec["acceptance"]["min_o"] = 7
    spec["axes"]["O"]["correctness_gate"]["m_below"] = 8
    target.write_text(yaml.safe_dump(spec))
    old = evaluation_for(OLD, bank)[1]
    new = evaluation_for(NEW, bank)[1]
    assert (old.version, new.version) == ("1.4.0", "1.5.0")
    assert (o_correctness_gate(old), o_correctness_gate(new)) == (5, 8)
    run = {"scores": dict(M=10, P=10, O=6), "detail": {}}
    assert protocol.stages(run, min_o=old.acceptance.min_o)["accepted"]
    assert not protocol.stages(run, min_o=new.acceptance.min_o)["accepted"]
    audit = protocol.snapshot([], NEW)
    assert audit["accepted_min_o"] == 7
    assert "metrics/smop/atomic/l1/1.5.0.yaml" in audit["scoring"]
    assert "metrics/smop/atomic/l1/1.4.0.yaml" not in audit["scoring"]
    assert evaluation_for(OLD, bank)[1].version == "1.4.0"


def test_two_files_for_same_version_are_ambiguous(bank):
    copytree(PRISM / "metrics", bank / "metrics")
    directory = bank / "metrics/l1"
    directory.mkdir(exist_ok=True)
    (directory / "1.4.0.yaml").write_bytes(
        (bank / "metrics/smop/atomic/l1/1.4.0.yaml").read_bytes()
    )
    with pytest.raises(ValueError, match="Две редакции"):
        evaluation_for(OLD, bank)


@pytest.mark.parametrize("number", ["001", "042", "100", "999", "000", "1", "01", "1000"])
def test_fixed_width_task_number(tmp_path, number):
    fields = dict(
        id=f"P1-1-{number}",
        name="test",
        category="B",
        difficulty="hard",
        prompt="test",
        dir=tmp_path,
    )
    if number in {"001", "042", "100", "999"}:
        assert Task(**fields).id == fields["id"]
    else:
        with pytest.raises(ValueError, match="001 до 999"):
            Task(**fields)


@pytest.mark.parametrize(
    "change, error",
    [
        ({"direction": "higher_is_beter"}, "direction"),
        ({"cpu_limit_s": 0}, "cpu_limit_s"),
        ({"table": [{"score": 10, "bound": float("nan")}, {"score": 2, "else": True}]}, "bound"),
        ({"table": []}, "else"),
        ({"table": [{"score": 10, "bound": 1}]}, "else"),
        ({"table": [{"score": 10}, {"score": 0, "else": True}]}, "bound"),
        (
            {
                "table": [
                    {"score": 10, "bound": 1},
                    {"score": 8, "bound": 0},
                    {"score": 2, "else": True},
                ]
            },
            "Пороги",
        ),
        ({"table": [{"score": 9, "bound": 0}, {"score": 2, "else": True}]}, "вне шкалы"),
    ],
)
def test_invalid_release_scoring_rejected(bank, change, error):
    copytree(PRISM / "metrics", bank / "metrics")
    path = bank / "metrics/smop/atomic/l1/1.4.0.yaml"
    spec = yaml.safe_load(path.read_text())
    spec["axes"]["O"]["b_rows_scoring"].update(change)
    path.write_text(yaml.safe_dump(spec))
    with pytest.raises(ValueError, match=error):
        evaluation_for(NEW, bank)


@pytest.mark.parametrize("gate", [{"m_belwo": 5}, {"m_below": 11}, {"m_below": -1}])
def test_bad_gate_does_not_silently_disable_optimization_check(bank, gate):
    copytree(PRISM / "metrics", bank / "metrics")
    path = bank / "metrics/smop/atomic/l1/1.4.0.yaml"
    spec = yaml.safe_load(path.read_text())
    spec["axes"]["O"]["correctness_gate"] = gate
    path.write_text(yaml.safe_dump(spec))
    with pytest.raises(ValueError, match="correctness_gate"):
        evaluation_for(NEW, bank)


def test_profiles_isolate_equal_versions(bank, monkeypatch):
    from harness.evaluation.validation import check_versions
    from harness.score.metrics import load_protocol_l1

    monkeypatch.setattr(protocol, "PRISM", bank)
    copytree(PRISM / "metrics", bank / "metrics")
    data = releases.manifest(bank, NEW)
    data["evaluation"]["smop_profile"] = "alternative"
    save(bank, data)
    directory = bank / "metrics/smop/alternative"
    with pytest.raises(ValueError, match="alternative"):
        protocol.snapshot([], NEW)
    for kind, version, original in [
        ("l1", "1.4.0", "smop/atomic/l1/1.4.0.yaml"),
        ("constitution", "1.3.0", "smop/atomic/constitution/1.3.0.yaml"),
    ]:
        path = directory / kind / f"{version}.yaml"
        path.parent.mkdir(parents=True)
        spec = yaml.safe_load((bank / "metrics" / original).read_text())
        if kind == "l1":
            spec["meta"].update(scorer="atomic", compatible_constitutions=["1.3.0"])
            spec["acceptance"]["min_o"] = 9
        else:
            spec["quality_thresholds"]["high"] = 9
        path.write_text(yaml.safe_dump(spec, allow_unicode=True))
    const, proto = evaluation_for(NEW, bank)
    legacy, old = evaluation_for(OLD, bank)
    assert proto.version == old.version and legacy.version == const.version
    assert proto.acceptance.min_o == 9 != old.acceptance.min_o
    assert const.thresholds["high"] == 9 != legacy.thresholds["high"]
    assert load_protocol_l1(bank, profile="alternative", version="1.4.0") == proto
    audit = protocol.snapshot([], NEW)
    assert {p for p in audit["scoring"] if p.startswith("metrics/smop")} == {
        "metrics/smop/alternative/l1/1.4.0.yaml",
        "metrics/smop/alternative/constitution/1.3.0.yaml",
    }
    result = dict(protocol_version=proto.version, constitution_version=const.version)
    check_versions(result, legacy, old)
    with pytest.raises(ValueError):
        check_versions(result, const, proto)
    check_versions(dict(result, smop_profile="alternative"), const, proto)
    path.unlink()
    with pytest.raises(ValueError, match="alternative"):
        evaluation_for(NEW, bank)
    assert evaluation_for(OLD, bank) == (legacy, old)


def test_incompatible_constitution_stops_planning(bank, monkeypatch):
    monkeypatch.setattr(protocol, "PRISM", bank)
    copytree(PRISM / "metrics", bank / "metrics")
    data = releases.manifest(bank, NEW)
    data["evaluation"]["protocol_version"] = "1.5.0"
    save(bank, data)
    with pytest.raises(ValueError, match="несовместим"):
        protocol.snapshot([], NEW)
    data["evaluation"]["constitution_version"] = "1.4.0"
    save(bank, data)
    assert evaluation_for(NEW, bank)[0].version == "1.4.0"
    path = bank / "metrics/smop/atomic/l1/1.5.0.yaml"
    spec = yaml.safe_load(path.read_text())
    spec["meta"]["scorer"] = "unimplemented"
    path.write_text(yaml.safe_dump(spec))
    with pytest.raises(ValueError, match="исполнитель"):
        protocol.snapshot([], NEW)


@pytest.mark.parametrize(
    "keys,value,error",
    [
        (("protocol", "level"), 2, "протокол L1"),
        (("protocol", "name"), "expert", "протокол L1"),
        (("axes", "S", "compile_check", "ceiling"), 11, "ceiling"),
        (("axes", "P", "applies_to"), ["A", "B"], "applies_to"),
        (("axes", "O", "b_rows_scoring", "table", -1, "score"), 10, "Балл не может расти"),
    ],
)
def test_inconsistent_l1_rules_rejected(bank, keys, value, error):
    copytree(PRISM / "metrics", bank / "metrics")
    path = bank / "metrics/smop/atomic/l1/1.4.0.yaml"
    spec = yaml.safe_load(path.read_text())
    target = spec
    for key in keys[:-1]:
        target = target[key]
    target[keys[-1]] = value
    path.write_text(yaml.safe_dump(spec))
    with pytest.raises(ValueError, match=error):
        evaluation_for(OLD, bank)
