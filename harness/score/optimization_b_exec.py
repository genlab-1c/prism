"""Ось O, исполнительная нога КАТЕГОРИИ B — оптимальность обращений к данным ИСПОЛНЕНИЕМ.

Близнец optimization_exec.py (категория A): там вход — растущий массив, единица работы — шаг
кода (oscript -codestat); здесь вход — растущая БАЗА, единица работы — поход в СУБД (техжурнал 1С).
Кандидат гоняется на лесенке perf.sizes (размер синтетической базы), число обращений к данным,
атрибутированных кандидату по Context, берётся из perf_run.measure_db_ops. Показатель роста p
сравнивается с p_opt задачи (эталон набором → p≈0). Балл — по таблице b_exec_scoring протокола L1.

Гейтинг (как у A): нет образа/раннера или замер не состоялся на размере → ось не измерена (None),
НЕ ноль. Метрика роста задаётся perf.count — либо число ОБРАЩЕНИЙ ("sdbl" по умолчанию,
"register"), либо число поднятых СТРОК ("rows", "reg_rows"). Первое семейство ловит «N+1»,
второе — «подними всё и разберись в коде»: походов столько же, а объём растёт. Автоотката
между семействами нет: нулевой счётчик на минимальном размере → N/A.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel

from harness.execute.onec.perf_run import measure_db_ops
from harness.schemas.profiles import TaskPerf
from harness.score.metrics import ProtocolL1
from harness.score.optimization import growth_exponent


class OptBExecResult(BaseModel):
    """Итог исполнительной оценки O одного кандидата категории B."""

    score: int | None  # балл по b_exec_scoring; None = ось не измерена
    growth: float | None = None  # показатель роста p (обращения ~ база^p)
    p_opt: float | None = None
    metric: str = ""  # по какому счётчику мерили рост: sdbl | reg_reads | rows | reg_rows
    counts: list[int] = []
    sizes: list[int] = []
    entry_point: str | None = None
    note: str = ""
    unmeasured: str | None = None
    fail_size: int | None = None


def score_o_b_exec(
    candidate_code: str,
    task_dir: Path,
    perf: TaskPerf | dict,
    protocol: ProtocolL1,
    work_dir: Path,
    entry_patterns: list[str],
    on_measure: Callable[[int, int, int], None] | None = None,
) -> OptBExecResult:
    """Прогнать кандидата на лесенке perf.sizes (размер базы), оценить класс роста обращений к СУБД."""
    if not isinstance(perf, dict):
        perf = perf.model_dump()  # TaskPerf (из конвейера) → dict
    sizes = list(perf.get("sizes") or [])
    p_opt = float(perf.get("p_opt", 0.0))
    minimum = protocol.axes["O"].min_sizes
    if len(sizes) < minimum:
        return OptBExecResult(
            score=None,
            unmeasured="invalid_profile",
            p_opt=p_opt,
            note=f"perf.sizes: нужно ≥{minimum} размеров базы",
        )

    count_mode = perf.get("count", "sdbl")
    scale = protocol.o_b_scoring_for(count_mode)
    measured = []
    for index, n in enumerate(sizes, 1):
        if on_measure:
            on_measure(index, len(sizes), n)
        r = measure_db_ops(candidate_code, task_dir, perf, n, work_dir / f"n{n}", entry_patterns)
        if not r.ok:
            return OptBExecResult(
                score=None,
                p_opt=p_opt,
                unmeasured=r.unmeasured or "execution_failed",
                fail_size=n,
                note=f"замер не состоялся на размере базы {n}: {r.note or r.result[:120]}",
            )
        measured.append(r)

    # метрика роста (perf.count) — ЧТО именно растёт. Два семейства, ловят разные пороки:
    #   ЧИСЛО ОБРАЩЕНИЙ — порок «N+1» (запрос или чтение через точку в цикле):
    #     sdbl     — все логические обращения к данным (дефолт: одно правило на все задачи);
    #     register — только чтения физтаблиц регистров (без шума для регистровых задач);
    #   ЧИСЛО СТРОК — порок «подними всё и разберись в коде» (походов столько же, объём растёт):
    #     rows     — строки по всем операторам кандидата (годится и там, где регистров нет);
    #     reg_rows — строки только из физтаблиц регистров.
    # Строчные метрики применимы, ТОЛЬКО если у правильного решения ответ ограничен: когда
    # perf.grow доращивает базу внутрь запрашиваемого множества, результат эталона растёт сам
    # и рост строк — свойство задачи, а не порок (см. память cat-b-o-rows-metric).
    by_mode = {
        "sdbl": ("sdbl", [m.cand_sdbl for m in measured]),
        "register": ("reg_reads", [m.cand_reg_reads for m in measured]),
        "rows": ("rows", [m.cand_rows for m in measured]),
        "reg_rows": ("reg_rows", [m.cand_reg_rows for m in measured]),
    }
    metric, counts = by_mode[count_mode]

    growth = growth_exponent(sizes, counts)
    if growth is None:
        return OptBExecResult(
            score=None,
            p_opt=p_opt,
            metric=metric,
            counts=counts,
            sizes=sizes,
            unmeasured="insufficient_counts",
            note=f"недостаточно данных для оценки роста счётчика {metric}",
        )

    # Шкала — под счётчик: рост объёма судится мягче роста числа обращений (см. протокол).
    score = scale.score_for(growth - p_opt)
    return OptBExecResult(
        score=score,
        growth=round(growth, 3),
        p_opt=p_opt,
        metric=metric,
        counts=counts,
        sizes=sizes,
    )


def aggregate_b_profiles(results: dict[str, OptBExecResult]) -> tuple[int | None, dict]:
    """Минимум по всем обязательным профилям. Один профиль сохраняет формат PRISM-1.0."""
    main = results["main"]
    detail = {**main.model_dump(exclude={"score"}), "leg": "O-исп-B"}
    if len(results) == 1:
        return main.score, detail
    detail.update(
        profiles={name: result.model_dump() for name, result in results.items()},
        aggregation="min",
        required_profiles=list(results),
    )
    missing = [name for name, result in results.items() if result.score is None]
    if missing:
        detail["unmeasured"] = "incomplete_profiles"
        detail["reason"] = "Нет замера: " + ", ".join(missing)
        return None, detail
    limiting = min(results, key=lambda name: results[name].score)
    selected = results[limiting]
    detail.update(selected.model_dump(exclude={"score"}), limiting_profile=limiting)
    return selected.score, detail
