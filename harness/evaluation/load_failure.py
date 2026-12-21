"""Доказательства отказа решения на нагрузке. Не изменяют исходную оценку."""

import re

from harness.bank.conditions import load_conditions
from harness.execute import measure_cache
from harness.execute.environment import activate
from harness.execute.onec.fixtures_gen import generate_fixtures_module
from harness.execute.onec.perf_run import (
    _PERF_HARNESS,
    _perf_key,
    _render_call,
    detect_entry_point,
    scale_fixtures,
)
from harness.utils.yaml import read_yaml


def _failed_assertion(task, spec, sample):
    """Сверяем исключение с точной строкой проверки после вызова кандидата."""
    n = sample.get("fail_size")
    if type(n) is not int or n not in spec["sizes"]:
        return False
    if sample.get("unmeasured") != "execution_failed":
        return False
    match = re.fullmatch(
        rf"замер не состоялся на размере базы {n}: КЛИЕНТ_ИСКЛЮЧЕНИЕ: "
        r'\{ОбщийМодуль\.Тесты\.Модуль\(([1-9]\d*)\)\}: ([^"\n]+)',
        sample.get("note") or "",
    )
    if not match:
        return False
    call = _render_call(spec["call"], n)
    if "КодКандидата.{{ENTRY}}" not in call:
        return False
    fixtures = scale_fixtures(read_yaml(task.dir / "fixtures.yaml"), n, spec["grow"])
    module = generate_fixtures_module(fixtures) + "\n" + _PERF_HARNESS.format(call=call)
    lines = module.splitlines()
    index = int(match[1]) - 1
    if index >= len(lines) or index <= module[: module.index("КодКандидата.{{ENTRY}}")].count("\n"):
        return False
    # Явная проверка контракта, а не произвольное исключение в модуле тестов.
    check = lines[index].strip()
    if check.startswith("ВызватьИсключение"):
        check = lines[index - 1].strip() + " " + check
    return bool(
        re.fullmatch(
            r'Если\s+.+\s+Тогда\s+ВызватьИсключение\s+"'
            + re.escape(match[2])
            + r'"\s*;?(?:\s*КонецЕсли;?)?',
            check,
        )
    )


def _control_passed(task, spec, n):
    code = task.canonical.read_text(encoding="utf-8-sig")
    entry = detect_entry_point(code, task.entry_point_patterns)
    if not entry:
        return False
    key = _perf_key(code, task.dir, spec, n, entry)
    control = measure_cache.get(key) if key else None
    return bool(control and control.get("ok") is True and control.get("size") == n)


def confirmed_load_failure(run, task, release, image_id, gate):
    """N/A только при проверенном отказе и успешном эталоне на каждом пропуске."""
    scores = run["scores"]
    detail = run["detail"].get("O") or {}
    if (
        scores.get("O") is not None
        or scores.get("M") is None
        or gate is None
        or scores["M"] < gate
        or detail.get("unmeasured") not in {"execution_failed", "incomplete_profiles"}
    ):
        return False
    if (
        not release
        or not re.fullmatch("sha256:[a-f0-9]{64}", image_id or "")
        or not task
        or not task.evaluation
        or not task.perf
        or not task.canonical
        or task.category != "B"
        or not task.optimization_applicable
    ):
        return False
    specs = {"main": task.perf, **{k: v[0] for k, v in task.additional_profiles().items()}}
    if len(specs) == 1 and "profiles" not in detail and "required_profiles" not in detail:
        samples = {"main": detail}
    else:
        samples = detail.get("profiles")
        if (
            not isinstance(samples, dict)
            or set(samples) != set(specs)
            or detail.get("required_profiles") != list(specs)
            or detail.get("unmeasured") != "incomplete_profiles"
        ):
            return False
    failed = False
    with activate(load_conditions(release).environment, image_id):
        for name, profile in specs.items():
            sample = samples[name]
            if not isinstance(sample, dict):
                return False
            value = sample.get("score")
            if value is not None:
                if (
                    type(value) not in (int, float)
                    or not 0 <= value <= 10
                    or sample.get("unmeasured")
                ):
                    return False
                continue
            spec = profile.model_dump()
            if not _failed_assertion(task, spec, sample) or not _control_passed(
                task, spec, sample["fail_size"]
            ):
                return False
            failed = True
    return failed
