from __future__ import annotations

import argparse
from pathlib import Path

from harness.bank import holdout
from harness.cli.ui import console


def cmd_artifacts(args: argparse.Namespace) -> int:
    """Развернуть запись оценок обратно в сырьё прогона (логи 1С как они были).

    Зачем команда. Раньше в записи лежали только хвосты логов, и любой ручной разбор
    («почему тут ноль?») требовал нового прогона 1С: минуты на запись, часы на выборку.
    Сырьё и так сохраняется хранилищем замеров, не хватало ссылки — теперь она в
    detail.M.run_key, а команда по ней достаёт артефакты.
    """
    import json

    from harness.bank.tasks import load_tasks
    from harness.evaluation.orchestrate import newest_auto, release_of
    from harness.execute import measure_cache

    if getattr(args, "export", False):
        if any((args.release, args.task, args.model, args.auto, args.out, args.run is not None)):
            raise ValueError("--export выгружает весь открытый банк. Уберите фильтры и --out")
        return _export_artifacts()
    if not args.task or not args.model:
        console.print("[red]укажите задачу и модель (или --export для выгрузки всего сырья)[/]")
        return 2

    if args.auto:
        path = Path(args.auto)
    else:
        task = next(
            (
                t
                for t in load_tasks(release=args.release)
                if t.id.casefold() == args.task.casefold()
            ),
            None,
        )
        if task is None:
            raise ValueError("Задача не найдена в выпуске. Проверьте --release и prism tasks")
        path = newest_auto(task.category, release=args.release)
    if path is None or not Path(path).exists():
        console.print("[red]нет файла оценок[/]")
        return 2
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    holdout.check_record(data)
    if args.release and release_of(data) != args.release:
        raise ValueError("Файл оценок относится к другому выпуску")
    found = [
        (g, r)
        for g in data.get("tasks", [])
        if g["task_id"].upper() == args.task.upper()
        for index, r in enumerate(g["runs"], 1)
        if args.run is None or r.get("run_index", index - 1) + 1 == args.run
        if args.model.lower() in g["model_name"].lower()
    ]
    if not found:
        console.print(f"[red]запись {args.task} · {args.model} не найдена в {path}[/]")
        return 2
    if len(found) > 1:
        raise ValueError("Несколько совпадений. Уточните модель и укажите номер попытки --run N")
    group, run = found[0]
    key = ((run.get("detail") or {}).get("M") or {}).get("run_key") or ""
    console.print(f"[bold]{group['task_id']} · {group['model_name']}[/]  оси {run.get('scores')}")
    if not key:
        console.print(
            "[yellow]у записи нет ссылки на сырьё (посчитана до того, как её стали "
            "сохранять) — пересчитайте запись, чтобы ссылка появилась[/]"
        )
        return 1
    raw = measure_cache.get(key) or measure_cache.bundle_get(key)
    if raw is None:
        console.print(
            f"[yellow]сырьё по ключу {key[:12]}… не найдено ни в хранилище замеров, "
            f"ни в выгрузке {measure_cache.BUNDLE.name} — пересчитайте запись[/]"
        )
        return 1
    if args.out:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        for name, field in (
            ("check.log", "check"),
            ("result.txt", "result"),
            ("load.log", "load"),
        ):
            (out / name).write_text(raw.get(field) or "", encoding="utf-8")
        console.print(f"→ {out}/ (check.log, result.txt, load.log)")
        return 0
    for title, field in (("компиляция (check.log)", "check"), ("тесты (result.txt)", "result")):
        body = (raw.get(field) or "").strip()
        console.print(f"\n[bold]{title}[/]")
        console.print(body[:4000] or "[dim](пусто)[/]")
    console.print(
        f"\n[dim]обращение к данным: {raw.get('db')}; "
        f"коды завершения: check={raw.get('check_rc', '').strip()} "
        f"enterprise={raw.get('ent_rc', '').strip()}[/]"
    )
    return 0


def _export_artifacts() -> int:
    """Собрать в репозиторий сырьё всех опубликованных оценок.

    Кэш замеров вне git, поэтому клонировавший репозиторий видел балл, но не мог проверить,
    откуда он взялся: логи 1С остались на машине, где шёл прогон. Выгрузка берёт только те
    прогоны, на которые ссылаются сами записи, и это доли процента кэша.
    """
    import json

    from harness import PRISM
    from harness.execute import measure_cache

    keys: set[str] = set()
    from harness.bank import releases
    from harness.evaluation.results import auto_files

    autos = sorted(
        {
            path
            for manifest in releases.registered()
            for path in auto_files(
                PRISM / "results" / "auto", manifest["id"], "experiment_*_auto_l1.json"
            )
        }
    )
    for path in autos:
        data = json.loads(path.read_text(encoding="utf-8"))
        holdout.check_record(data)
        for group in data.get("tasks", []):
            for run in group.get("runs", []):
                k = ((run.get("detail") or {}).get("M") or {}).get("run_key")
                if k:
                    keys.add(k)

    items: dict[str, dict] = {}
    missing = 0
    for k in sorted(keys):
        raw = measure_cache.get(k) or measure_cache.bundle_get(k)
        if raw is None:
            missing += 1
            continue
        items[k] = raw
    written = measure_cache.bundle_write(items)
    size = measure_cache.BUNDLE.stat().st_size / 1e6
    console.print(f"→ {measure_cache.BUNDLE.relative_to(PRISM)}: {written} прогонов, {size:.1f} МБ")
    if missing:
        console.print(
            f"[yellow]{missing} записей ссылаются на сырьё, которого нет ни в кэше, "
            f"ни в прежней выгрузке — их разбор потребует пересчёта[/]"
        )
    return 1 if missing else 0
