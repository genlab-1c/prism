"""Статическая проверка связей между файлами платформенной задачи."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from harness.bank.fixtures import check_fixtures
from harness.bank.tasks import Task, main_profile_paths
from harness.execute.onec.perf_run import scale_fixtures
from harness.execute.onec.runner import SUB_RE
from harness.generate.context import SpecMetadataProvider
from harness.schemas.controls import ControlManifest
from harness.utils.yaml import read_yaml

# Обрезка текста исключения в tests.bsl. Служебный префикс 1С
# «{ОбщийМодуль.КодКандидата.Модуль(NN)}: Ошибка при вызове метода контекста (…): »
# занимает около 85 символов, поэтому Лев(ОписаниеОшибки(), 100) режет ровно там, где
# начинается сам текст ошибки, и платформенный маркер теряется — балл P завышается.
# Наблюдалось на B3 и B5: 15 сегментов корпуса, минимум у двух маркер срезан посередине
# («Ошибка при вызове ме», «{Общи»). Харнесс лог и так хранит целиком (LOG_LIMIT).
_TRUNCATED_ERROR_RE = re.compile(
    r"\b(?:Лев|Left|Сред|Mid)\s*\(\s*ОписаниеОшибки\s*\(\s*\)", re.IGNORECASE
)


def _mapping(path: Path) -> dict:
    try:
        data = read_yaml(path)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise ValueError(f"{path.name}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: ожидается YAML-словарь")
    return data


def _check_entry(task: Task, path: Path) -> None:
    names = SUB_RE.findall(path.read_text(encoding="utf-8-sig"))
    # Для эталона нельзя использовать запасной выбор первой функции кандидата.
    if not any(re.fullmatch(p, n, re.I) for p in task.entry_point_patterns for n in names):
        raise ValueError(
            f"{path.relative_to(task.dir)}: точка входа не совпадает с entry_point_patterns"
        )


def load_controls(task: Task) -> ControlManifest | None:
    folder = task.dir / "controls"
    path = folder / "manifest.yaml"
    if folder.is_symlink() or path.is_symlink():
        raise ValueError("Ссылки в controls/ запрещены")
    if not path.exists():
        return None
    try:
        manifest = ControlManifest.model_validate(_mapping(path))
    except ValueError as exc:
        raise ValueError(f"controls/manifest.yaml: {exc}") from exc
    if manifest.lock_before_read and not task.lock_order_check:
        raise ValueError("controls/manifest.yaml: lock_before_read требует lock_order_check")
    files = {f.name: f for f in folder.glob("*.bsl")}
    diff = set(manifest.passed) ^ files.keys()
    if diff:
        raise ValueError(f"controls/manifest.yaml: расхождение списка файлов {sorted(diff)}")
    for f in files.values():
        if f.is_symlink() or not f.is_file():
            raise ValueError(f"controls/{f.name}: требуется обычный файл")
        _check_entry(task, f)
    return manifest


def _check_links(task: Task) -> None:
    spec = _mapping(task.dir / "config_spec.yaml")
    objects = SpecMetadataProvider(spec).call("list_objects", {}).splitlines()
    missing = set(task.expected_objects).difference(objects)
    if missing:
        raise ValueError(f"metadata.expected_objects: в config_spec.yaml нет {sorted(missing)}")
    document = task.candidate_object_document
    if document and document not in spec.get("documents", {}):
        raise ValueError(f"interface.candidate_object_document: неизвестный документ {document}")
    _check_entry(task, task.dir / "canonical.bsl")
    load_controls(task)
    alternative = task.dir / "alternative.bsl"
    if alternative.exists():
        _check_entry(task, alternative)
    fixtures = _mapping(task.dir / "fixtures.yaml")
    try:
        check_fixtures(spec, fixtures)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise ValueError(f"fixtures.yaml: {exc}") from exc
    task.validate_main_profile()
    if task.perf is None:
        return
    main, anchor = main_profile_paths(task.dir)
    profiles = {str(main.relative_to(task.dir)): (task.perf, anchor)}
    profiles.update({f"profiles/{k}.yaml": v for k, v in task.additional_profiles().items()})
    for filename, (profile, baseline) in profiles.items():
        _check_entry(task, baseline)
        try:
            # Одной синтетической единицы достаточно для проверки связей профиля.
            if profile.grow:
                check_fixtures(spec, scale_fixtures(fixtures, 1, profile.grow))
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise ValueError(f"{filename}: grow: {exc}") from exc


def validate_platform_package(task: Task) -> list[str]:
    """Ошибки одного пакета. Не запускает код кандидата, 1С и внешние инструменты."""
    required = ["config_spec.yaml", "fixtures.yaml", "tests.bsl", "canonical.bsl"]
    try:
        main, anchor = (str(p.relative_to(task.dir)) for p in main_profile_paths(task.dir))
    except ValueError as exc:
        return [str(exc)]
    if task.requires_platform_profile or task.perf is not None:
        required.extend([main, anchor])
    errors = [f"нет файла {name}" for name in required if not (task.dir / name).is_file()]
    if task.perf is None and (task.dir / anchor).exists():
        errors.append(f"{anchor} без профиля {main}")
    if not task.prompt.strip() or not task.entry_point_patterns:
        errors.append("task.yaml: пустое условие или список точек входа")
    if errors:
        return errors
    try:
        tests = (task.dir / "tests.bsl").read_text(encoding="utf-8-sig")
        if not tests.strip():
            errors.append("tests.bsl: пустой файл")
        elif not task.candidate_object_document and "{{ENTRY}}" not in tests:
            errors.append("tests.bsl: нет вызова {{ENTRY}}")
        if match := _TRUNCATED_ERROR_RE.search(tests):
            errors.append(
                f"tests.bsl обрезает текст исключения ({match[0]}…) — теряется маркер оси P"
            )
        _check_links(task)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, re.error) as exc:
        errors.append(str(exc))
    return errors
