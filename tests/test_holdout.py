"""Проверки разделения без доступа к настоящему закрытому банку."""

import json
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from shutil import copytree
from types import SimpleNamespace

import pytest
import yaml

from harness import PRISM
from harness.bank import holdout, releases
from harness.bank.tasks import load_tasks
from harness.cli import main
from harness.execute import measure_cache
from harness.generate.hashing import compute_hash
from harness.generate.runner.mock import build_mock_runner
from harness.report.publish import aggregate
from harness.score.metrics import evaluation_for
from tools.check_holdout import check

RELEASE = "prism-1.1-1226"


def _bank(base, names, **more):
    (base / "releases").mkdir(parents=True)
    spec = {"id": RELEASE, "tasks": []}
    if "holdout" in more:
        copytree(PRISM / "metrics", base / "metrics")
        copytree(PRISM / "generation/context", base / "generation/context")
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
    assert main(["tasks", "--release", RELEASE]) == 0
    with pytest.raises(SystemExit) as exc:
        main(["generate", "--category", "B", "--release", RELEASE, "--split", "all", "--mock"])
    assert exc.value.code == 2
    assert holdout.current() == "open"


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


def test_cli_mock_private_without_real_pack(tmp_path, monkeypatch):
    n = releases.manifest(PRISM, RELEASE)["holdout"]["count"]
    names = [f"secret{i}" for i in range(n)]
    private = _bank(tmp_path / "private", names)
    monkeypatch.setenv("PRISM_HOLDOUT_ROOT", str(private))
    with holdout.session("holdout"):
        runner = build_mock_runner("stub", release=RELEASE, verbose=False)
        exp = runner.run_experiment("B", release=RELEASE, runs=1)
        assert exp.audit["split"] == "holdout"
        assert {t.task_id for t in exp.task_results} == set(names)
        folder = runner.results_dir / "runs" / RELEASE / exp.experiment_name
        path = folder / (exp.experiment_name + ".json")
        assert path.is_relative_to(private) and path.exists()
        assert list(folder.glob("*.parts"))
        with pytest.raises(ValueError):
            runner.run_experiment("B", release=RELEASE, resume="../escape")
    with pytest.raises(SystemExit):
        main(["score", "--experiment", str(path)])
    with pytest.raises(SystemExit):
        main(
            [
                "score",
                "--split",
                "holdout",
                "--experiment",
                str(path),
                "--out",
                str(tmp_path / "outside.json"),
            ]
        )
    assert not (tmp_path / "outside.json").exists()


def test_public_guard(banks):
    public, _ = banks
    report = Path("notes.md")
    new_serial = "P1-1-" + "998"
    (public / report).write_text(new_serial)
    assert check(public, [report]) == [report]
    (public / report).write_text("P11-" + "998")
    assert check(public, [report]) == [report]
    (public / report).write_text(json.dumps(dict(split="all", response="hidden")))
    assert check(public, [report]) == [report]
    assert not check(public, [Path("tasks/prism-1/1.1/shown/task.yaml")])


@pytest.mark.parametrize(
    ("name", "content", "blocked"),
    [
        ("export.yaml", yaml.safe_dump(dict(audit=dict(split="holdout"))), True),
        (
            "export.yml",
            yaml.safe_dump(dict(audit=dict(split="all")), default_flow_style=True),
            True,
        ),
        ("export.json", json.dumps(dict(audit=dict(split="all"))), True),
        ("notes.md", "split: allowed", False),
        ("export.yaml", "audit:\n  split: open\n", False),
        ("data.csv", "task,score\nP1-1-" + "998,7", True),
        ("P1-1-" + "998.png", "", True),
        ("results/trace.JSONL", "", True),
    ],
)
def test_guard_without_private_manifest(banks, monkeypatch, name, content, blocked):
    public, _ = banks
    monkeypatch.delenv("PRISM_HOLDOUT_ROOT")
    path = Path(name)
    (public / path).parent.mkdir(exist_ok=True)
    (public / path).write_text(content)
    assert check(public, [path]) == ([path] if blocked else [])


def test_guard_rejects_private_paths(banks):
    public, private = banks
    (public / "link").symlink_to(private, target_is_directory=True)
    paths = [Path("link/export.txt"), Path("../private/export.txt"), Path("private_sample.png")]
    (private / "export.txt").write_text("data")
    (public / paths[-1]).touch()
    assert check(public, paths) == paths


def test_public_projection_and_equal_task_weights():
    sections = {"open": {"a", "b"}, "holdout": {"private-id"}, "all": {"a", "b", "private-id"}}
    experiment, result = {"task_results": []}, {"tasks": []}
    answer = "confidential-code"
    for tid, score in (("a", 9), ("b", 6), ("private-id", 0)):
        raw = dict(model_id="provider/id", task_id=tid, total_cost=0.1, runs=[])
        scored = dict(model_id="provider/id", task_id=tid, runs=[])
        for i in range(2):
            stamp = dict(run_index=i, response_hash=compute_hash(answer))
            raw["runs"].append(
                dict(**stamp, response=answer, success=True, context_trace=["secret-trace"])
            )
            scored["runs"].append(
                dict(**stamp, scores=dict.fromkeys("SMOPQ", score), detail={"M": {"status": "ok"}})
            )
        experiment["task_results"].append(raw)
        result["tasks"].append(scored)
    models = {"provider/id": ("public_key", 2)}
    const, _ = evaluation_for(RELEASE)
    tasks = {
        tid: SimpleNamespace(id=tid, category="B", optimization_applicable=True)
        for tid in sections["all"]
    }
    experiment["task_results"][0]["runs"][0]["api_requests"] = [
        {"status": 200, "quantization": "FP8"},
        {"status": 200, "quantization": "private-id"},
        {"status": 503, "quantization": "fp4"},
    ]
    experiment["task_results"][0]["runs"][0]["reasoning_effort"] = "medium"
    experiment["task_results"][-1]["runs"][1]["reasoning_effort"] = "private-id"
    (row,) = aggregate(experiment, result, models, sections, tasks, const)
    assert row["reasoning_efforts"] == {"medium": 1, "unknown": 5}
    assert row["requested_quantization"] is None
    assert row["quantization_by_request"] == {"fp8": 1, "unknown": 1}
    assert row["preview"]["successes"] == [0, 0, 3]
    assert row["preview"]["pairs"] == 3
    assert row["preview"]["spread"] == 0
    assert row["preview"]["search_tokens"] is None
    assert row["all"]["scores"]["Q"] == 5
    assert row["open"]["scores"]["Q"] == 7.5
    assert row["all"]["cost_usd"] == 0.3
    assert not any(
        token in json.dumps(row) for token in ("private-id", "secret-trace", answer, "provider/id")
    )
    scored["runs"][0]["scores"]["M"] = "leak"
    with pytest.raises(ValueError):
        aggregate(experiment, result, models, sections, tasks, const)
    result["tasks"].pop()
    with pytest.raises(ValueError, match="пары"):
        aggregate(experiment, result, models, sections, tasks, const)


def test_publish_ranks_before_rounding():
    # Первая модель теряет 0,01 за 210 попыток. Оба средних отображаются как 8,0000.
    const, _ = evaluation_for(RELEASE)
    task = SimpleNamespace(id="t", category="B", optimization_applicable=False)
    models = {key: (key, 210) for key in ("lower", "higher")}
    raw, scored = [], []
    for key, (_, n) in models.items():
        answers, runs = [], []
        for i in range(n):
            stamp = dict(run_index=i, response_hash=compute_hash("code"))
            answers.append(dict(**stamp, response="code", success=True))
            m, q = 8, 8
            if key == "lower" and i < 3:
                m, q = (9, 8.33) if i < 2 else (6, 7.33)
            runs.append(dict(**stamp, scores=dict(S=8, M=m, P=8, O=None, Q=q), detail={}))
        raw.append(dict(model_id=key, task_id="t", total_cost=0, runs=answers))
        scored.append(dict(model_id=key, task_id="t", runs=runs))
    rows = aggregate(
        {"task_results": raw}, {"tasks": scored}, models, {"all": {"t"}}, {"t": task}, const
    )
    assert [row["all"]["scores"]["Q"] for row in rows] == [8, 8]
    assert [row["model"] for row in rows] == ["higher", "lower"]


def test_publish_preview_only_for_complete_experiment(banks, monkeypatch):
    from harness.evaluation import protocol
    from harness.report import publish

    public, _ = banks
    monkeypatch.setattr(publish, "PRISM", public)
    monkeypatch.setattr(protocol, "PRISM", public)
    monkeypatch.setattr(publish, "load_tasks", lambda **kw: load_tasks(public, **kw))
    with holdout.session("all"):
        base = holdout.storage() / "results"
        source = base / "demo.json"
        path = base / "auto/demo_auto_l1.json"
        tasks = load_tasks(public, release=RELEASE)
        const, proto = evaluation_for(RELEASE, public)
        audit = publish.snapshot(tasks, RELEASE, protocol=proto)
        audit["planned_runs"] = {"mock": 1}
        record = {"release": RELEASE, "audit": audit}
        raw, scores = [], []
        for t in tasks:
            pair = dict(task_id=t.id, model_id="mock/echo", total_cost=0)
            stamp = dict(run_index=0, response_hash=compute_hash(t.prompt))
            raw.append(dict(**pair, runs=[dict(**stamp, success=True, response=t.prompt)]))
            scores.append(
                dict(**pair, runs=[dict(**stamp, scores=dict.fromkeys("SMOPQ", 10), detail={})])
            )
        source.write_text(json.dumps(dict(**record, experiment_name="demo", task_results=raw)))
        result = dict(
            **record,
            experiment_id="demo",
            edition="core",
            evaluator_id="auto_l1",
            tasks=scores,
            constitution_version=const.version,
            protocol_version=proto.version,
        )
        path.write_text(json.dumps(result))
    payload = publish.publish(path, dry_run=True)
    assert payload["models"][0]["all"]["attempts"] == 2

    def check_public_data(data):
        # Метки есть в тестовом банке и трассе. Проверяем также значения без имён полей.
        text = json.dumps(data, ensure_ascii=False)
        for marker in (
            "private_sample",
            "private_trace_marker",
            "fake/provider",
            "prompt",
            "response_hash",
            "context_trace",
            "api_requests",
        ):
            assert marker not in text

    check_public_data(payload)
    with pytest.raises(ValueError, match="freeze"):
        publish.publish(path, dry_run=False)
    assert not (public / "results").exists()
    scores[0]["runs"][0]["response_hash"] = "mismatch"
    path.write_text(json.dumps(result))
    with pytest.raises(ValueError, match="подтверждённого"):
        publish.publish(path, dry_run=True)

    # Имитируем завершённый выпуск на двух синтетических задачах в tmp_path.

    copytree(PRISM / "environments", public / "environments")
    digest = holdout.freeze(RELEASE, public)
    with holdout.session("all"):
        audit.update(publish.snapshot(tasks, RELEASE))
    assert audit["holdout_sha256"] == digest

    def select_model(key, mid):
        params = dict(temperature=0.1, max_tokens=65536)
        identity = dict(model=key, provider="direct", api_id=mid, adapter="openai_compat")
        entry = SimpleNamespace(
            provider="direct",
            id=mid,
            model_key=key,
            capabilities=["tools"],
            route_snapshot=lambda: identity,
        )
        config = SimpleNamespace(
            models={key: entry}, profiles={RELEASE: {"model_params": {key: params}}}
        )
        monkeypatch.setattr(publish, "load_generation", lambda: config)
        audit["planned_runs"] = {key: 2}
        audit["generation_routes"] = {
            key: dict(**identity, **params, capabilities=entry.capabilities)
        }

        context = releases.context_profile(public, releases.manifest(public, RELEASE)["generation"])
        audit["limits"] = context.limits.model_dump(exclude={"temperature", "max_tokens"})
        record["prompt_profile"] = dict(
            context=context.model_dump(), metadata_max_tokens=context.limits.max_tokens
        )
        for row in raw:
            row["route"] = dict(audit["generation_routes"][key])
            for attempt in row["runs"]:
                attempt["context_trace"] = [dict(kind="model", content="private_trace_marker")]
                attempt["api_requests"] = [
                    dict(
                        channel="openai_compat",
                        requested_model=mid,
                        status=200,
                        stage=stage,
                        reasoning_effort=None,
                        **settings,
                    )
                    for stage, settings in [
                        ("metadata", dict(temperature=0, max_tokens=context.limits.max_tokens)),
                        ("code", params),
                    ]
                ]
        for row in scores:
            row["route"] = dict(audit["generation_routes"][key])

    select_model("example", "fake/provider")
    scores[0]["runs"][0]["response_hash"] = raw[0]["runs"][0]["response_hash"]
    for row in raw + scores:
        row["model_id"] = "fake/provider"
        row["runs"][0]["outcome"] = "solution"
        row["runs"].append(dict(row["runs"][0], run_index=1))
    source.write_text(json.dumps(dict(**record, experiment_name="demo", task_results=raw)))
    path.write_text(json.dumps(result))
    route = audit["generation_routes"]["example"]
    route["temperature"] = 1
    source.write_text(json.dumps(dict(**record, experiment_name="demo", task_results=raw)))
    with pytest.raises(ValueError, match="маршрут"):
        publish.publish(path, dry_run=False)
    route["temperature"] = 0.1
    call = raw[0]["runs"][0]["api_requests"][0]
    call["max_tokens"] = 512
    source.write_text(json.dumps(dict(**record, experiment_name="demo", task_results=raw)))
    for preview in (True, False):
        with pytest.raises(ValueError, match="инференса"):
            publish.publish(path, dry_run=preview)
    call["max_tokens"] = record["prompt_profile"]["metadata_max_tokens"]
    source.write_text(json.dumps(dict(**record, experiment_name="demo", task_results=raw)))
    run = scores[-1]["runs"][0]
    for field in ("constitution_version", "protocol_version"):
        path.write_text(json.dumps(result | {field: "0.0.0"}))
        with pytest.raises(ValueError, match="Версии"):
            publish.publish(path, dry_run=False)
    run["scores"].update(M=0, O=None)
    path.write_text(json.dumps(result))
    with pytest.raises(ValueError, match="Q не соответствует"):
        publish.publish(path, dry_run=False)
    run["scores"]["Q"] = 6.67
    run["detail"] = {
        "O": {
            "unmeasured": "incomplete_profiles",
            "profiles": {"main": {"score": None, "unmeasured": "execution_failed"}},
        }
    }
    path.write_text(json.dumps(result))
    with pytest.raises(ValueError, match="Неполные нагрузочные профили оси O у 1 из"):
        publish.publish(path, dry_run=False)
    for detail in ({"status": "infra_error"}, {"reason": "исполнение не состоялось"}):
        run["detail"] = {"M": detail}
        path.write_text(json.dumps(result))
        with pytest.raises(ValueError, match="Не все попытки"):
            publish.publish(path, dry_run=False)
    assert not (public / "results").exists()
    run["detail"] = {}
    env = dict(
        profile="atomic-1",
        platform_version="8.3.27",
        build="8.3.27.1508",
        image_id="sha256:" + "a" * 64,
    )
    for wrong in (
        None,
        dict(env, profile="other"),
        dict(env, build="8.3.27.1509"),
        dict(env, image_id="tag"),
    ):
        path.write_text(json.dumps(result | {"execution_environment": wrong}))
        for preview in (True, False):
            with pytest.raises(ValueError, match="окружения|сборка"):
                publish.publish(path, dry_run=preview)
    assert not (public / "results").exists()
    result["execution_environment"] = env
    path.write_text(json.dumps(result))
    payload = publish.publish(path, dry_run=False)
    assert payload["models"][0]["model_key"] == "example"
    assert payload["models"][0]["provider"] == "direct"
    assert payload["models"][0]["inference"] == "direct"
    assert payload["models"][0]["inference_status"] == "direct"
    assert payload["models"][0]["holdout"]["scores"]["Q"] == 6.67
    out = public / "results/public" / f"{RELEASE}.json"
    assert json.loads(out.read_text()) == payload
    assert payload["sha256"] == digest
    assert payload["integrity"] == audit["integrity"]
    check_public_data(json.loads(out.read_text()))
    assert publish.publish(path, dry_run=False) == payload
    audit["planned_runs"] = {"example": 1}
    source.write_text(json.dumps(dict(**record, experiment_name="demo", task_results=raw)))
    with pytest.raises(ValueError, match="два испытания"):
        publish.publish(path, dry_run=False)
    assert json.loads(out.read_text()) == payload
    select_model("second", "another/provider")
    for row in raw + scores:
        row["model_id"] = "another/provider"
    source2 = base / "second.json"
    path2 = base / "auto" / "second_auto_l1.json"
    source2.write_text(json.dumps(dict(**record, experiment_name="second", task_results=raw)))
    path2.write_text(json.dumps(result | {"experiment_id": "second"}))
    updated = publish.publish(path2, dry_run=False)
    assert [row["model"] for row in updated["models"]] == ["example", "second"]
    assert updated["revision"] != payload["revision"]
    check_public_data(json.loads(out.read_text()))
    assert "another/provider" not in out.read_text()


@pytest.mark.parametrize("split", ["holdout", "all"])
def test_check_selected_release_uses_manifest_only(tmp_path, monkeypatch, split):
    from harness.evaluation import check

    n = releases.manifest(PRISM, RELEASE)["holdout"]["count"]
    private = _bank(tmp_path / "private", [f"example{i}" for i in range(n)])
    monkeypatch.setenv("PRISM_HOLDOUT_ROOT", str(private))
    monkeypatch.setattr(
        check.catalog, "is_current", lambda: pytest.fail("unrelated public catalog")
    )
    with holdout.session(split):
        section = check._check_tasks(RELEASE)
        assert any("example0" in text for _, text in section["items"])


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


def test_publication_without_code_needs_only_environment_profile():
    from harness.report.publish import _check_environment

    manifest = {"evaluation": {"environment_profile": "atomic-2"}}
    tasks = {"t": SimpleNamespace(category="B")}
    run = dict(outcome="refused", scores=dict.fromkeys("SMOPQ"))
    result = dict(
        execution_environment={"profile": "atomic-2"}, tasks=[dict(task_id="t", runs=[run])]
    )
    _check_environment(result, manifest, tasks)
    run.update(outcome="solution", scores=dict.fromkeys("SMOPQ", 0))
    with pytest.raises(ValueError, match="сборка"):
        _check_environment(result, manifest, tasks)


def test_freeze_can_retry_when_manifest_replace_fails(banks, monkeypatch):
    public, private = banks
    manifest = public / "releases" / f"{RELEASE}.yaml"
    original = manifest.read_bytes()
    replace = Path.replace

    def fail(source, target):
        if target == manifest:
            raise OSError("no space")
        return replace(source, target)

    with monkeypatch.context() as m:
        m.setattr(Path, "replace", fail)
        with pytest.raises(OSError, match="no space"):
            holdout.freeze(RELEASE, public)
    assert manifest.read_bytes() == original
    assert not (private / ".secrets" / RELEASE).exists()
    assert holdout.freeze(RELEASE, public) == holdout.freeze(RELEASE, public)


def test_opening_frozen_bank_keeps_generation_and_scoring_compatible(banks, monkeypatch):
    from harness.evaluation import protocol

    public, _ = banks
    monkeypatch.setattr(protocol, "PRISM", public)
    holdout.freeze(RELEASE, public)
    manifest = public / "releases" / f"{RELEASE}.yaml"
    with holdout.session("all"):
        tasks = load_tasks(public, release=RELEASE)
        audit = protocol.snapshot(tasks, RELEASE)
        data = yaml.safe_load(manifest.read_text())
        data.update(status="open", opened_at="2026-12-18", title="Updated")
        manifest.write_text(yaml.safe_dump(data))
        current = load_tasks(public, release=RELEASE)
        assert protocol.snapshot(current, RELEASE) == audit
        source = dict(audit=audit, task_results=[{"task_id": t.id} for t in tasks])
        assert protocol.scoring_snapshot(source, current, RELEASE, None)["generation_pinned"]
        audit["integrity"]["revision"] += 1
        with pytest.raises(ValueError, match="редакция"):
            protocol.scoring_snapshot(source, current, RELEASE, None)


def test_failure_after_install_keeps_salt_and_passport(banks, monkeypatch):
    public, private = banks
    manifest = public / "releases" / f"{RELEASE}.yaml"
    replace = Path.replace

    def fail_after_install(source, target):
        installed = replace(source, target)
        if target == manifest:
            raise OSError("interrupted after rename")
        return installed

    with monkeypatch.context() as m:
        m.setattr(Path, "replace", fail_after_install)
        with pytest.raises(OSError, match="after rename"):
            holdout.freeze(RELEASE, public)
    key = private / ".secrets" / RELEASE
    salt = key.read_bytes()
    stamp = releases.manifest(public, RELEASE)["integrity"]
    assert holdout.freeze(RELEASE, public) == stamp["holdout_digest"]
    assert key.read_bytes() == salt
