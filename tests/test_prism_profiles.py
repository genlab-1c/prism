import pytest

from harness.bank.tasks import Task, load_tasks
from harness.evaluation import orchestrate
from harness.schemas.profiles import TaskPerf
from harness.score.metrics import load_protocol_l1
from harness.score.optimization_b_exec import OptBExecResult


@pytest.fixture
def package(tmp_path):
    profiles = tmp_path / "profiles"
    profiles.mkdir()
    (profiles / "extra.yaml").write_text(
        "count: rows\np_opt: 0\nsizes: [4,8,16]\ngrow: {}\ncall: '{{ENTRY}}()'\n"
    )
    (profiles / "extra_baseline.bsl").write_text("baseline")
    return Task(
        id="test",
        category="B",
        name="test",
        prompt="test",
        difficulty="medium",
        dir=tmp_path,
        perf=TaskPerf(p_opt=0, sizes=[4, 8, 16], call="{{ENTRY}}()", grow={}),
    )


@pytest.mark.parametrize("names", [["../extra"], ["main"], ["extra", "extra"]])
def test_bad_names(package, names):
    package.scored_profiles = names
    with pytest.raises(ValueError):
        package.additional_profiles()


def test_missing_anchor(package):
    package.scored_profiles = ["extra"]
    (package.dir / "profiles/extra_baseline.bsl").unlink()
    with pytest.raises(ValueError):
        package.additional_profiles()


@pytest.mark.parametrize(
    "enabled,extra,expected", [(True, 6, 6), (True, None, None), (False, 6, 10)]
)
def test_profile_aggregation(monkeypatch, package, enabled, extra, expected):
    calls = []

    def score(code, directory, spec, protocol, work, patterns, on_measure):
        calls.append(work)
        return OptBExecResult(score=10 if spec.count == "sdbl" else extra)

    monkeypatch.setattr(orchestrate.onec, "available", lambda: True)
    monkeypatch.setattr(orchestrate, "score_o_b_exec", score)
    package.scored_profiles = ["extra"] if enabled else []
    value, detail = orchestrate._score_optimization(
        package, "body", load_protocol_l1(), package.dir, orchestrate.Instruments()
    )
    assert value == expected
    assert len(set(calls)) == 1 + int(enabled)
    if enabled:
        assert detail["profiles"]["extra"]["score"] == extra
    else:
        assert "profiles" not in detail


def test_pilot_scored_profiles():
    tasks = {t.id: t for t in load_tasks(release="prism-1.1-1226")}
    for number in (1, 2, 3, 4, 9, 10, 12, 13, 14, 15, 16, 17, 18, 19, 22):
        task = tasks[f"P1-1-{number:03}"]
        name = "background" if number == 16 else "rows"
        profiles = task.additional_profiles()
        assert list(profiles) == [name], task.id
        spec, anchor = profiles[name]
        assert spec.count == ("reg_rows" if number == 22 else "rows")
        assert spec.p_opt == 0
        assert task.perf.count == ("rows" if number == 16 else "sdbl")
        assert "ВызватьИсключение" in spec.call, task.id
        assert anchor.read_bytes() != task.canonical.read_bytes(), task.id


def test_document_profile_invokes_handler_on_write(package):
    package.scored_profiles = ["extra"]
    profile = package.dir / "profiles" / "extra.yaml"
    profile.write_text(profile.read_text().replace("{{ENTRY}}()", "Док.Записать()"))
    with pytest.raises(ValueError, match="incomplete"):
        package.additional_profiles()
    package.candidate_object_document = "Заказ"
    assert "extra" in package.additional_profiles()
    profile.write_text(profile.read_text().replace("Док.Записать()", "Сообщить(1)"))
    with pytest.raises(ValueError, match="incomplete"):
        package.additional_profiles()


@pytest.mark.parametrize(
    "counts, expected", [([0, 2, 4], None), ([1, 2, 0], None), ([1, 2, 4], 4), ([3, 3, 3], 10)]
)
def test_growth_endpoints(package, monkeypatch, counts, expected):
    from harness.execute.onec.perf_run import DbOpsResult
    from harness.score import optimization_b_exec

    samples = dict(zip(package.perf.sizes, counts, strict=True))

    def measure(code, directory, profile, n, work, patterns):
        return DbOpsResult(size=n, ok=True, cand_sdbl=samples[n])

    monkeypatch.setattr(optimization_b_exec, "measure_db_ops", measure)
    result = optimization_b_exec.score_o_b_exec(
        "", package.dir, package.perf, load_protocol_l1(), package.dir, []
    )
    assert result.score == expected
    assert result.counts == counts
    if expected is None:
        assert result.growth is None and result.note
