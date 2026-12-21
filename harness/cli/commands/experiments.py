"""Команды управления экспериментами и стабильный JSON для автоматизации."""

import math
import sys
from contextlib import ExitStack
from time import sleep

from harness.bank import holdout
from harness.cli.commands.generation import configured_runner
from harness.cli.output import emit, status_panel
from harness.experiments import registry as reg
from harness.experiments.lifecycle import execute, stop
from harness.generate.usage.pricing import RUB_PER_USD
from harness.schemas.logging import COMPONENTS, LEVELS
from harness.settings import execution_settings, worker_limit
from harness.utils import diagnostics as diag
from harness.utils.diagnostic_files import read_records

FIELDS = "release category tasks models runs edition concurrency max_cost retries mock score score_concurrency runner endpoint reasoning_effort quantization openrouter_provider metadata_max_tokens repeat_reason".split()


def install(sub, ge):
    run = sub.add_parser(
        "run",
        parents=[ge],
        add_help=False,
        help="эксперимент от генерации до оценки",
        description="Генерация и оценка SMOP. Укажите --models и --yes для запросов к API.",
        epilog="Без API и Docker: prism run --tasks P1-1-001 --mock --score later --yes. Для предварительного просмотра замените --yes на --dry-run.",
    )
    run.add_argument(
        "--score",
        choices=("after", "parallel", "later"),
        default="after",
        help="after — после генерации (по умолчанию), parallel — параллельно, later — пропустить до prism score или resume",
    )
    run.add_argument(
        "--score-concurrency",
        type=int,
        help="параллельность оценки из config/execution.yaml или окружения",
    )
    run.add_argument(
        "--runner",
        choices=("docker", "local"),
        default="docker",
        help="где выполнять проверку (по умолчанию Docker)",
    )
    run.add_argument("--yes", action="store_true", help="подтвердить запуск")
    run.set_defaults(func=dispatch)
    for name, hint in dict(
        experiments="локальные эксперименты",
        status="прогресс эксперимента",
        logs="журнал событий",
        results="баллы и попытки",
        errors="ошибки генерации и оценки",
        usage="токены и расходы",
        resume="продолжить по сохранённому плану run или generate",
        stop="остановить после текущих пар",
    ).items():
        p = sub.add_parser(
            name,
            help=hint,
            description=hint.capitalize() + ".",
            epilog={
                "status": "Без ID выбирается самый свежий активный прогон, иначе последний по времени.",
                "logs": "Пример: prism logs ID --follow. Для остановки просмотра нажмите Ctrl+C.",
                "resume": "Пример: prism resume ID --yes. Использует сохранённый план run или generate.",
                "stop": "Останавливает только указанный прогон. Продолжение через prism resume ID --yes.",
            }.get(name),
        )
        if name != "experiments":
            p.add_argument(
                "id",
                nargs="?" if name == "status" else None,
                help="ID или имя из prism experiments",
            )
        if name in ("experiments", "status"):
            p.add_argument("--release", help="фильтр по ID выпуска из prism releases")
        if name == "resume":
            p.add_argument(
                "--extend",
                action="store_true",
                help="перенести ответы в новый запуск с текущим составом задач",
            )
            p.add_argument(
                "--dry-run",
                action="store_true",
                help="показать объём дополнения без записи и запросов",
            )
            p.add_argument("--concurrency", type=int, help="потоки генерации при продолжении")
            p.add_argument("--score-concurrency", type=int, help="потоки оценки при продолжении")
            p.add_argument(
                "--yes", action="store_true", help="подтвердить продолжение эксперимента"
            )
            p.add_argument(
                "--score",
                choices=("after", "parallel", "later"),
                help="изменить момент проверки при продолжении",
            )
        if name == "logs":
            p.add_argument(
                "--diagnostics",
                action="store_true",
                help="технический журнал вместо событий прогресса",
            )
            p.add_argument(
                "--level", type=str.upper, choices=LEVELS, help="минимальный уровень диагностики"
            )
            p.add_argument("--component", choices=COMPONENTS, help="компонент технического журнала")
        if name in ("status", "logs"):
            p.add_argument(
                "--follow",
                action="store_true",
                help="обновлять каждые 2 секунды, --json выдаёт JSON Lines",
            )
        p.add_argument("--split", choices=holdout.SPLITS, default="open")
        p.set_defaults(func=dispatch)
    ge.add_argument("--yes", action="store_true", help="подтвердить запросы к API")
    ge.set_defaults(score="later", score_concurrency=None, runner="docker")


def prepare(a):
    if a.edition != "core":
        raise ValueError("Для экспериментов доступно издание core")
    if a.mock not in (None, "stub", "canonical") or a.score not in ("after", "parallel", "later"):
        raise ValueError("Неверный режим запуска")
    if not a.mock and not a.models and not getattr(a, "dry_run", False):
        raise ValueError("Укажите --models или --mock")
    if a.mock and (
        a.models
        or getattr(a, "reasoning_effort", None)
        or getattr(a, "quantization", None)
        or getattr(a, "endpoint", None)
        or a.openrouter_provider
        or a.metadata_max_tokens is not None
    ):
        raise ValueError("--mock использует только модель mock/echo")
    execution = execution_settings()
    a.concurrency = worker_limit(execution, "generation", a.concurrency)[0]
    a.score_concurrency = worker_limit(execution, "scoring", a.score_concurrency)[0]
    if a.retries is not None and a.retries < 0:
        raise ValueError("Неверное число потоков или повторов запроса")
    if a.max_cost is not None and (not math.isfinite(a.max_cost) or a.max_cost <= 0):
        raise ValueError("--max-cost должен быть положительным числом в USD")
    display = not getattr(a, "json", False) and not getattr(a, "dry_run", False)
    if a.mock:
        from harness.cli.commands.generation import _log
        from harness.cli.progress.generation import GenerationProgress
        from harness.generate.runner.mock import build_mock_runner

        generator = build_mock_runner(
            a.mock,
            release=a.release,
            verbose=display,
            concurrency=a.concurrency,
            progress_factory=GenerationProgress if display else None,
            log=_log if display else None,
        )
        generator.max_cost = a.max_cost
    else:
        generator = configured_runner(a, display=display)
    generator.show_details = getattr(a, "details", False)
    est = generator.estimate(
        a.category, model_keys=a.models, task_ids=a.tasks, release=a.release, runs=a.runs
    )
    plan = {k: getattr(a, k, None) for k in FIELDS}
    if plan["retries"] is None:
        plan["retries"] = generator.params.get("retries", 3)
    if a.mock:
        generator.retries = plan["retries"]
    for optional in ("endpoint", "reasoning_effort", "quantization"):
        if plan[optional] is None:
            plan.pop(optional)
    return (
        generator,
        plan,
        dict(
            plan=plan,
            routes=est["routes"],
            prompt_profile=est["prompt_profile"],
            pairs=est["pairs"],
            attempts=est["attempts"],
            by_model_rub={k: round(v * RUB_PER_USD, 4) for k, v in est["by_model"].items()},
            estimate_rub=round(est["total"] * RUB_PER_USD, 4),
            unknown_price=est["unknown_price"],
            note="Без дополнительных раундов поиска и повторов запросов",
        ),
    )


def run(a):
    resume = None
    if a.command == "resume":
        path = reg.find(a.id)
        diag.bind(run_id=reg.short(path.stem))
        if path.is_symlink():
            raise ValueError("Нельзя продолжить архивную ссылку")
        holdout.check_record(reg.read(path))
        folder = reg.parts(path)
        if not (folder / "plan").is_file():
            raise ValueError("Для старых запусков используйте generate --resume с исходным планом")
        saved = reg.read(folder / "plan")
        if (
            not set(FIELDS) - {"endpoint", "reasoning_effort", "quantization"}
            <= set(saved)
            <= set(FIELDS)
            or saved["edition"] != "core"
            or saved["runner"] not in ("docker", "local")
        ):
            raise ValueError("Некорректный план")
        if reg.active(folder):
            raise ValueError("Эксперимент уже запущен")
        if a.score:
            saved["score"] = a.score
        # План хранит первоначальные лимиты. Ресурсы текущего запуска выбираем заново.
        for key in ("concurrency", "score_concurrency"):
            saved.pop(key)
        vars(a).update(saved)
        if getattr(a, "extend", False):
            a.tasks = None
        elif getattr(a, "dry_run", False):
            raise ValueError("Для предпросмотра дополнения укажите --extend")
        diag.bind(release=a.release)
        resume = path.stem
    elif getattr(a, "resume", None):
        legacy = reg.find(a.resume)
        diag.bind(run_id=reg.short(legacy.stem))
        if legacy.is_symlink() or (reg.parts(legacy) / "plan").exists():
            raise ValueError("Для управляемого запуска используйте prism resume ID")
        record = reg.read(legacy)
        holdout.check_record(record)
        if reg.release_of(record) != a.release or record["category"] != a.category:
            raise ValueError("Другой выпуск или категория эксперимента")
        resume = legacy.stem
    generator, plan, estimate = prepare(a)
    extending = a.command == "resume" and getattr(a, "extend", False)
    if extending:
        from harness.generate.runner.extension import extend

        preview = extend(path, generator, plan, preview=True)
        if a.dry_run:
            return preview
    if getattr(a, "dry_run", False):
        return estimate
    if not getattr(a, "yes", False) and not (a.command == "generate" and a.mock):
        raise ValueError(
            "Для запуска подтвердите план флагом --yes. Предпросмотр через run --dry-run"
        )

    def notice(key):
        print(f"PRISM · {key}  ·  prism status {key} --follow", file=sys.stderr, flush=True)

    if not a.mock and (not extending or preview["new_attempts"]):
        from harness.generate.adapters.registry import ADAPTER_REQUIRED_KEYS
        from harness.settings import credentials_env

        env = credentials_env()
        missing = [
            key
            for key in a.models
            if any(
                not env.get(k)
                for k in ADAPTER_REQUIRED_KEYS.get(generator.models[key].access.adapter, ())
            )
        ]
        if missing:
            raise ValueError("Не настроены ключи для " + ", ".join(missing))
    if extending:
        resume = extend(path, generator, plan, preview=False)
    if a.command == "generate" and resume:
        generator.run_experiment(
            a.category,
            model_keys=a.models,
            task_ids=a.tasks,
            release=a.release,
            runs=a.runs,
            edition_name=a.edition,
            resume=resume,
            repeat_reason=a.repeat_reason,
        )
        summary = reg.inspect_run(legacy)
    else:
        summary = execute(plan, generator, notice, resume)
    if getattr(generator, "route_settings", None):
        summary["routing"] = dict(
            provider=generator.provider,
            gateway=generator.profile.gateway,
            cost_rub=round(generator.journal.cost * RUB_PER_USD + generator.journal.rub, 5),
            unknown_price=generator.journal.unknown,
        )
    if a.command == "generate":
        summary["path"] = str(reg.find(summary["experiment"]))
    diag.log.info(
        "run_summary",
        extra={
            **summary.get("generation", {}),
            "scored": summary.get("evaluation", {}).get("completed"),
            "tokens": summary.get("usage", {}).get("tokens"),
        },
    )
    return summary


def lookup(a):
    key = a.command
    if key in ("generate", "run", "resume"):
        return run(a)
    if key == "experiments":
        return dict(experiments=reg.catalog(a.release))
    if key == "status" and not a.id:
        rows = reg.catalog(a.release)
        if not rows:
            raise ValueError("Нет экспериментов")
        a.id = rows[0]["id"]
    path = reg.find(a.id)
    if key == "logs" and a.diagnostics:
        # Диагностику читаем даже при повреждении результатов или чекпойнта.
        return dict(
            status="running" if reg.active(reg.parts(path)) else "inactive",
            diagnostics=True,
            events=read_records(
                holdout.storage(), reg.short(path.stem), a.offsets, a.level, a.component
            ),
        )
    data = reg.inspect_run(path, details=key in ("errors", "results"), diagnose=key == "status")
    if getattr(a, "release", None) and a.release != data["release"]:
        raise ValueError("Другой выпуск")
    if key == "stop":
        return stop(path)
    if key == "logs":
        return dict(
            status=data["status"], events=list(reg.events(path, data["release"], a.offsets))
        )
    if key == "usage":
        return dict(id=data["id"], **data["usage"])
    if key == "errors":
        return dict(
            id=data["id"],
            errors=[
                x
                for x in data["attempts"]
                if not x.get("in_progress")
                and (not x["success"] or (x["scores"] and x["scores"].get("M") != 10))
            ],
        )
    return data


def dispatch(a):
    if a.command == "logs" and (a.level or a.component) and not a.diagnostics:
        raise ValueError("--level и --component требуют --diagnostics")
    a.offsets = {}
    watch = a.command == "status" and a.follow and not a.json
    last = None
    live = None
    try:
        with ExitStack() as stack:
            if watch:
                from rich.live import Live

                from harness.cli.ui import console

                if console.is_terminal and not console.is_dumb_terminal:
                    live = stack.enter_context(
                        Live(
                            console=console,
                            auto_refresh=False,
                            redirect_stdout=False,
                            redirect_stderr=False,
                        )
                    )
            while True:
                data = lookup(a)
                if live:
                    if data != last:
                        live.update(status_panel(data), refresh=True)
                elif not (watch and data == last) and not (
                    a.command == "logs" and not data["events"] and a.follow
                ):
                    emit(data, a.json, pretty=bool(data.get("diagnostics") and not a.follow))
                last = data
                if not getattr(a, "follow", False) or (
                    a.command in ("status", "logs")
                    and data["status"] not in ("running", "stopping")
                ):
                    break
                sleep(2)
    except KeyboardInterrupt:
        return 130
    return int(
        data.get("ok") is False
        or (a.command in ("run", "generate", "resume") and data.get("status") == "incomplete")
    )
