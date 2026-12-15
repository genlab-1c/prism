"""Ось O, исполнительная нога (категория A) — алгоритмическая оптимальность ИСПОЛНЕНИЕМ.

Зачем: в алгоритмике A статический анализатор perf-антипаттернов не находит, и O-авто
у всех упирается в 10 (моделей не различает). Поэтому оптимальность мерится запуском:
решение гоняется на лесенке размеров входа (perf.yaml), число выполненных операций берётся
из oscript -codestat (детерминировано, от машины не зависит), показатель роста p сравнивается
с оптимальным для задачи p_opt. Балл — по отклонению d = p − p_opt (таблица exec_scoring
протокола). Стоимость встроенных команд учитывается подменой (harness/score/cost_model.py).

Гейтинг: нет раннера / нет perf-данных / не нашли функцию → ось не измерена (score=None).
Не исполнился на минимальном размере → None. Таймаут на больших размерах → 2 (слишком медленно).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from pydantic import BaseModel

from harness.execute.runner import Runner, get_runner
from harness.schemas.profiles import TaskPerf
from harness.score.cost_model import HELPERS, HELPERS_LINES, instrument
from harness.score.meaning import detect_entry_point
from harness.score.metrics import ProtocolL1
from harness.score.optimization import growth_exponent

OK_MARKER = "PRISM_O_OK"

# Прогон под -codestat кратно медленнее обычного исполнения (инструментирование счётчика
# + подменённые аналоги встроенных). Бюджет выше, чем у оси M, иначе корректные O(n²)-решения
# в него не укладываются. Считается ПРОЦЕССОРНОЕ время, а не настенное: настенное зависит от
# того, чем ещё занята машина, и балл начинал зависеть от очереди. Значение живёт в протоколе
# (exec_scoring.cpu_limit_s); константа ниже — запасное, если протокол его не задаёт.
O_EXEC_TIMEOUT_S = 60


class OptExecResult(BaseModel):
    """Итог исполнительной оценки O одного кандидата."""

    score: int | None  # балл по exec_scoring; None = ось не измерена
    growth: float | None = None  # показатель роста p (число операций ~ N^p)
    p_opt: float | None = None  # оптимальный показатель для задачи
    ops: list[int] = []  # операций на каждом размере
    sizes: list[int] = []
    entry_point: str | None = None
    note: str = ""
    unmeasured: str | None = None
    # Где именно замер сорвался. Номер строки — в координатах КОДА МОДЕЛИ, а не
    # замерочного файла: в файле выше лежит блок хелперов, и сырые номера сбивают с толку.
    fail_size: int | None = None
    fail_line: int | None = None
    fail_message: str = ""


_LINE_RE = re.compile(r"Error in line:?\s*(\d+)")


def _locate(raw: str, candidate_lines: int) -> tuple[int | None, str]:
    """Строка кода МОДЕЛИ и человеческий текст ошибки из вывода OneScript.

    Замерочный файл — это блок хелперов, потом код модели, потом генератор входа из
    perf.yaml. Поэтому номер строки из сообщения сдвинут на длину хелперов, и без перевода
    «Error in line: 72» читается как несуществующая строка 72 ответа модели.
    """
    message = raw.rsplit(" / ", 1)[-1].strip(" }") if " / " in raw else raw.strip()
    found = _LINE_RE.search(raw)
    if not found:
        return None, message
    file_line = int(found.group(1))
    if file_line <= HELPERS_LINES:
        return None, f"{message} (внутри инструментированных хелперов, строка {file_line})"
    if file_line > candidate_lines:
        return None, f"{message} (в генераторе входа из perf.yaml)"
    return file_line - HELPERS_LINES, message


def _subst(snippet: str, n: int, entry: str) -> str:
    return snippet.replace("{n}", str(n)).replace("{entry}", entry)


def _count_ops(stat_path: Path, candidate_lines: int) -> int:
    """Сумма count по строкам ≤ candidate_lines (тело хелперов+кандидата, без генерации входа)."""
    fileinfo = next(iter(json.loads(stat_path.read_text(encoding="utf-8")).values()))
    return sum(
        v["count"]
        for section, lines in fileinfo.items()
        if isinstance(lines, dict)
        for ln, v in lines.items()
        if isinstance(v, dict) and int(ln) <= candidate_lines
    )


def score_o_exec(
    candidate_code: str,
    perf: TaskPerf,
    entry_patterns: list[str],
    protocol: ProtocolL1,
    work_dir: Path,
    name: str = "candidate",
    runner: Runner | None = None,
    timeout: int = O_EXEC_TIMEOUT_S,
) -> OptExecResult:
    """Прогнать кандидата на лесенке perf.sizes, оценить класс роста против p_opt.

    timeout — лимит на размер (сек). Меньший лимит уместен для якорной проверки в check:
    там достаточно факта «медленный» (таймаут → балл «слишком медленно»), точное число не нужно.
    """
    runner = runner or get_runner()
    if not runner.available():
        return OptExecResult(
            score=None, unmeasured="tool_unavailable", note=runner.unavailable_reason()
        )

    entry = detect_entry_point(candidate_code, entry_patterns)
    if entry is None:
        return OptExecResult(
            score=None, unmeasured="no_entry", note="в коде кандидата не найдено ни одной функции"
        )

    code = HELPERS + "\n" + instrument(candidate_code)  # хелперы + инструментированный кандидат
    candidate_lines = code.count("\n") + 1  # строки тела (генерация входа — ниже)
    work_dir.mkdir(parents=True, exist_ok=True)

    timeout = protocol.o_exec_scoring().cpu_limit_s or timeout
    ops, sizes = [], []
    for n in perf.sizes:
        body = (
            _subst(perf.gen, n, entry)
            + "\n"
            + _subst(perf.call, n, entry)
            + f'\nСообщить("{OK_MARKER}");'
        )
        script = work_dir / f"{name}.operf.os"
        stat = work_dir / f"{name}.operf.json"
        stat.unlink(missing_ok=True)
        script.write_text(code + "\n" + body, encoding="utf-8")
        res = runner.run_os_codestat(script, stat, timeout=timeout)
        if res.timed_out:  # сторож по НАСТЕННЫМ часам: окружение, а не код → ось не измерена
            return OptExecResult(
                score=None,
                p_opt=perf.p_opt,
                ops=ops,
                sizes=sizes,
                entry_point=entry,
                unmeasured="timeout",
                note=f"сторожевой лимит окружения на размере {n} — замер не состоялся",
            )
        if res.cpu_exhausted:
            if ops:  # на меньших размерах считалось, а тут исчерпал бюджет → слишком медленно
                return OptExecResult(
                    score=protocol.o_exec_scoring().table[-1].score,
                    growth=None,
                    p_opt=perf.p_opt,
                    ops=ops,
                    sizes=sizes,
                    entry_point=entry,
                    note=f"исчерпан бюджет процессорного времени на размере {n} — слишком медленно",
                )
            return OptExecResult(
                score=None,
                p_opt=perf.p_opt,
                entry_point=entry,
                unmeasured="cpu_exhausted",
                note=f"бюджет процессорного времени исчерпан уже на размере {n}",
            )
        if OK_MARKER not in res.stdout or not stat.exists():
            raw = (res.stderr or res.stdout)[-400:].strip()
            line, message = _locate(raw, candidate_lines)
            where = f"строка {line} кода модели" if line else "место не определилось"
            return OptExecResult(
                score=None,
                p_opt=perf.p_opt,
                entry_point=entry,
                fail_size=n,
                fail_line=line,
                fail_message=message,
                unmeasured="execution_failed",
                note=f"не исполнился на размере {n}: {where} · {message}",
            )
        ops.append(_count_ops(stat, candidate_lines))
        sizes.append(n)

    growth = growth_exponent(sizes, ops)
    if growth is None:
        return OptExecResult(
            score=None,
            ops=ops,
            sizes=sizes,
            p_opt=perf.p_opt,
            entry_point=entry,
            unmeasured="insufficient_counts",
            note="недостаточно данных для оценки роста",
        )

    score = protocol.o_exec_scoring().score_for(growth - perf.p_opt)  # отклонение от оптимума
    return OptExecResult(
        score=score,
        growth=round(growth, 2),
        p_opt=perf.p_opt,
        ops=ops,
        sizes=sizes,
        entry_point=entry,
    )
