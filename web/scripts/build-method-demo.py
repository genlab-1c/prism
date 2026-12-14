"""Сырые логи для интерактивного разбора на странице методологии (прототип).

Берёт несколько генераций из корпуса и пересчитывает их через харнесс ТОЛЬКО из кэша
замеров (results/.measure_cache): 1С и OneScript не запускаются. По пути перехватывает
сырьё каждого прогона (вывод компилятора, result.txt тестов, codestat, счётчики техжурнала)
и кладёт его в web/src/data/method_demo.json (в git: на сборочной машине кэша нет). Баллы не пересчитываются в корпус и
нигде не сохраняются, это только выгрузка логов для витрины.

Запуск из корня prism:  uv run python web/scripts/build-method-demo.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

PRISM = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PRISM))

from harness.evaluation import orchestrate  # noqa: E402
from harness.execute import measure_cache  # noqa: E402
from harness.execute.runner import get_runner  # noqa: E402

# (задача, имя модели в корпусе, файл gen/ на витрине)
CASES = [
    ("B10", "GPT-5 Mini", "gpt-5-mini"),
    ("B10", "YandexGPT 5 Lite", "yandexgpt-5-lite"),
    ("B2", "DeepSeek V4 Pro 0813", "deepseek-v4-pro-0813"),
    ("A1", "Claude Sonnet 4.6", "claude-sonnet-4-6"),
    ("B2", "Claude Opus 5.5", "claude-opus-5-5"),
]
OUT = PRISM / "web" / "src" / "data" / "method_demo.json"
TOP_LINES = 6  # codestat: сколько самых «горячих» строк показать


class Miss(RuntimeError):
    pass


def main() -> None:
    hits: list[dict] = []
    kinds: dict[str, str] = {}  # ключ кэша → вид прогона (run_os, check_os, codestat, onec_perf…)
    real_get, real_key = measure_cache.get, measure_cache.key

    def spy_key(kind: str, *parts: str) -> str:
        k = real_key(kind, *parts)
        kinds[k] = kind
        return k

    def spy_get(k: str):
        raw = real_get(k) or measure_cache.bundle_get(k)
        if raw is None:  # промах = пришлось бы гонять 1С/OneScript по-настоящему
            raise Miss(k)
        hits.append({**raw, "_kind": kinds.get(k, "")})
        return raw

    measure_cache.get, measure_cache.key = spy_get, spy_key
    runner = get_runner()
    out = {}
    for task, model, slug in CASES:
        hits.clear()
        cat = task[0]
        exp = orchestrate.newest_experiment(cat)
        try:
            res = orchestrate.run(exp, "core", runner, model_names={model}, task_ids={task})
        except Miss as e:
            raise SystemExit(f"{task} · {model}: в кэше нет замера {e}. Выгрузка прервана.") from e
        run = res["tasks"][0]["runs"][0]
        logs = split_logs(hits)
        for ax in ("O", "P"):  # ось не измерена (гейт) → её сырьё только запутает
            if run["scores"].get(ax) is None:
                logs[ax] = []
        out[f"{slug}/{task}"] = {"scores": run["scores"], "logs": logs}
        print(f"✓ {task} · {model}: {len(hits)} сырых прогонов")
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"→ {OUT.relative_to(PRISM)}")


def split_logs(hits: list[dict]) -> dict:
    """Сырьё по осям: что показал бы инженер, открыв логи прогона."""
    logs: dict[str, list[dict]] = {"S": [], "M": [], "O": [], "P": []}
    for raw in hits:
        kind = raw["_kind"]
        if "check" in raw:  # кат. B: один прогон 1С → компиляция (S) + тесты (M, P)
            logs["S"].append({"src": "1С /CheckModules · check.log", "text": raw["check"].strip()})
            res = (raw.get("result") or "").strip()
            logs["M"].append(
                {
                    "src": "1С · result.txt",
                    "text": res.replace("; ", ";\n") if res else "(пусто: до тестов не дошло)",
                }
            )
            exc = [x.strip() for x in res.split(";") if "ИСКЛЮЧЕНИЕ" in x]
            logs["P"].append(
                {
                    "src": "1С · исключения платформы из result.txt",
                    "text": "\n".join(exc) if exc else "исключений платформы нет",
                }
            )
        elif kind == "onec_perf":  # кат. B, ось O: техжурнал на базе размера n
            logs["O"].append(
                {
                    "src": f"техжурнал 1С · база {raw['size']}",
                    "text": (
                        f"size={raw['size']}\n"
                        f"cand_sdbl={raw['cand_sdbl']}      # обращений кода модели к данным\n"
                        f"cand_dbeng={raw['cand_dbeng']}\n"
                        f"cand_reg_reads={raw['cand_reg_reads']}\n"
                        f"total_sdbl={raw['total_sdbl']}    # вместе с обвязкой теста\n"
                        f"result={raw['result']}"
                    ),
                }
            )
        elif kind == "codestat":  # кат. A, ось O: codestat OneScript на входе очередного размера
            logs["O"].append(
                {
                    "src": f"OneScript -codestat · замер {len(logs['O']) + 1}",
                    "text": codestat_top(raw.get("_stat") or ""),
                }
            )
        elif kind == "check_os":  # кат. A, ось S: проверка синтаксиса OneScript
            text = (raw["stdout"] + raw["stderr"]).strip() or "(пусто)"
            logs["S"].append({"src": f"OneScript -check · код возврата {raw['rc']}", "text": text})
        elif kind == "run_os":  # кат. A, ось M: прогон скрытых тестов
            text = (raw["stdout"] + raw["stderr"]).strip() or "(пусто)"
            logs["M"].append({"src": f"OneScript · тесты · код возврата {raw['rc']}", "text": text})
    for ax in logs:
        logs[ax] = logs[ax][:4]
    return logs


def codestat_top(stat_text: str) -> str:
    """Самые исполняемые строки из отчёта codestat (сырые числа, без пересчёта)."""
    try:
        stat = json.loads(stat_text)
    except ValueError:
        return stat_text[:1500]
    rows = []
    for mod in stat.values():
        for meth, lines in mod.items():
            if meth.startswith("#") or not isinstance(lines, dict):
                continue
            for ln, v in lines.items():
                rows.append((v.get("count", 0), meth, ln))
    rows.sort(reverse=True)
    total = sum(r[0] for r in rows)
    head = [f"всего исполнений строк: {total:,}".replace(",", " ")]
    if any(r[1].startswith("Призма") for r in rows[:TOP_LINES]):
        head.append(
            "# Призма* — обёртки харнесса над Найти/НайтиСтроки: шаг за каждый просмотренный элемент"
        )
    head += [f"{meth}:{ln:<5} count={c:,}".replace(",", " ") for c, meth, ln in rows[:TOP_LINES]]
    return "\n".join(head)


if __name__ == "__main__":
    main()
