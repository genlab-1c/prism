"""Замер оси O ИСПОЛНЕНИЕМ для категории B — обращения кандидата к данным (техжурнал 1С).

Идея — близнец категории A: A растит массив и считает шаги кода; B растит БАЗУ и считает
ПОХОДЫ В СУБД. Решение набором даёт плоский счёт (O(1) запросов), «запрос в цикле» — растущий.

Как (проверено спайком, см. память cat-b-o-exec-techlog):
 1. база растится до размера N (scale_fixtures: +N элементов справочника под группой + движения);
 2. на СЕССИЮ ПрогонаЗамера включается техжурнал (logcfg.xml в /opt/1cv8t/conf — только этот
    процесс его прочитает), кандидат зовётся один раз замерочным вызовом (perf.call);
 3. события SDBL/DBV8DBEng парсятся; кандидату принадлежит событие, если в его Context есть
    «КодКандидата.Модуль» (стройка фикстур идёт под «Тесты.Модуль» и отсекается).
Счёт детерминирован (тот же код + та же база → то же число), как codestat в A.

Снимается ДВА рода счётчиков, и они ловят разные пороки:
 • число обращений (cand_sdbl / cand_reg_reads) — «N+1»: запрос или чтение через точку в цикле;
 • число поднятых строк (cand_rows / cand_reg_rows) — «подними всё и разберись в коде»:
   походов столько же, а объём растёт. Разница видна на живом примере: SUM в запросе
   возвращает 1 строку при любой базе, выборка строк с суммированием в BSL — по строке
   на элемент. Какой счётчик берётся для балла, задаёт perf.count.

Раннер — тот же образ prism-onec, что и корректностный прогон (оси M/P): образ один,
СЕАНС отдельный (лог включён, база больше, зовём замерочным вызовом, а не проверками).
"""

from __future__ import annotations

import copy
import re
import shutil
import subprocess
from pathlib import Path

import yaml
from pydantic import BaseModel

from harness.bank.task_yaml import read_task_yaml
from harness.execute import measure_cache
from harness.execute.docker import run_container
from harness.execute.onec.assemble import CAND_CONTEXT, assemble_run_config, module_marker
from harness.execute.onec.cache import assembly_inputs
from harness.execute.onec.fixtures_gen import NOW_MARKER
from harness.execute.onec.runner import _empty_cfg_cache, detect_entry_point, image_ref
from harness.execute.onec.techlog import belongs_to, events, fields
from harness.utils.yaml import read_yaml

# logcfg: все события → /work/techlog. Включаем ТОЛЬКО перед сессией замера.
LOGCFG = """<?xml version="1.0"?>
<config xmlns="http://v8.1c.ru/v8/tech-log">
  <log location="/work/techlog" history="4">
    <event><ne property="Name" value=""/></event>
    <property name="All"/>
  </log>
</config>
"""

STEP_TIMEOUT_S = 180

# Замерочный харнесс: подменяет tests.bsl. Строит (растимую) базу и зовёт кандидата ОДИН раз
# замерочным вызовом perf.call. Возврат в формате раннера, чтобы прогон считался состоявшимся.
_PERF_HARNESS = """Функция ПрогнатьТест() Экспорт
\tСоздатьФикстуры();
\t{call};
\tВозврат "PASSED=1;TOTAL=1;perf";
КонецФункции
"""


class DbOpsResult(BaseModel):
    """Обращения кандидата к данным на одном размере базы."""

    size: int
    cand_sdbl: int = 0  # логических обращений к данным (SDBL) в контексте кандидата
    cand_dbeng: int = 0  # низкоуровневых обращений к движку файловой БД
    cand_reg_reads: int = 0  # чтений физтаблиц регистров (_AccumRg*/_InfoRg*/_AccRg*) кандидатом
    cand_rows: int = 0  # СТРОК, поднятых кандидатом из СУБД (все операторы)
    cand_reg_rows: int = 0  # из них строк из физтаблиц регистров
    total_sdbl: int = 0  # всего SDBL в сессии (для диагностики шума)
    result: str = ""  # строка result.txt (маркер, что прогон состоялся)
    ok: bool = False
    note: str = ""
    unmeasured: str | None = None


def _subst_unit(value, ref: str):
    """В шаблоне записи '$unit' → ссылка на синтетический элемент этой единицы i."""
    return ref if value == "$unit" else value


def scale_fixtures(fixtures: dict, n: int, grow: dict) -> dict:
    """Дописать в базу n синтетических «единиц» по спеке grow (композиция блоков).

    grow (все блоки опциональны, комбинируются; единицы связаны индексом i, ссылка на новый
    элемент справочника этой единицы = "$unit" в шаблонах записей):
      name_prefix: префикс ref/наименования новых элементов (по умолч. «Перф»)
      catalog:      {name, parent?, owner?, attrs?}         — элемент справочника
      accumulation: {register, registrar, record}           — движение регистра накопления
      information:  {register, record}                       — запись независимого РС
      accounting:   {register, registrar, record}            — проводка регистра бухгалтерии
      fixed:        {size, grow}                             — постоянная часть нагрузки
      extra_movements: список дополнительных блоков accumulation
    В information.record значение "$index" заменяется порядковым номером единицы.
    record — шаблон записи (ключ→значение как в fixtures.yaml); "$unit" подставляется новым элементом.
    """
    # Ошибка в имени блока не должна превращать замер в прогон на неизменной базе.
    unknown = grow.keys() - {
        "name_prefix",
        "catalog",
        "accumulation",
        "information",
        "accounting",
        "extra_movements",
        "fixed",
    }
    if unknown:
        raise ValueError(f"grow: неизвестные блоки {sorted(unknown)}")
    # Постоянная часть с отдельным префиксом создаётся до растущего фона.
    fixed = grow.get("fixed")
    if "fixed" in grow and (
        not isinstance(fixed, dict)
        or type(fixed.get("size")) is not int
        or fixed["size"] < 1
        or not isinstance(fixed.get("grow"), dict)
    ):
        raise ValueError("grow.fixed: требуются положительный целый size и словарь grow")
    fx = (
        scale_fixtures(fixtures, fixed["size"], fixed["grow"]) if fixed else copy.deepcopy(fixtures)
    )
    prefix = grow.get("name_prefix", "Перф")
    movements = list(grow.get("extra_movements", []))
    if primary := grow.get("accumulation"):
        movements.insert(0, primary)
    for i in range(1, n + 1):
        ref = f"{prefix}{i}"
        cat = grow.get("catalog")
        if cat:
            item = {"ref": ref, "Наименование": f"{prefix} {i}"}
            if cat.get("parent"):
                item["parent"] = cat["parent"]
            if cat.get("owner"):
                item["owner"] = cat["owner"]
            for k, v in (cat.get("attrs") or {}).items():
                item[k] = _subst_unit(v, ref)
            fx.setdefault("catalogs", {}).setdefault(cat["name"], []).append(item)
        for acc in movements:
            block = fx.setdefault("register_records", {}).setdefault(acc["register"], {})
            block["registrar"] = acc["registrar"]
            block.setdefault("records", []).append(
                {"Период": NOW_MARKER, **{k: _subst_unit(v, ref) for k, v in acc["record"].items()}}
            )
        inf = grow.get("information")
        if inf:
            fx.setdefault("info_records", {}).setdefault(inf["register"], []).append(
                {
                    "Период": NOW_MARKER,
                    **{
                        k: (i if v == "$index" else _subst_unit(v, ref))
                        for k, v in inf["record"].items()
                    },
                }
            )
        acn = grow.get("accounting")
        if acn:
            block = fx.setdefault("accounting_records", {}).setdefault(acn["register"], {})
            block["registrar"] = acn["registrar"]
            block.setdefault("records", []).append(
                {"Период": NOW_MARKER, **{k: _subst_unit(v, ref) for k, v in acn["record"].items()}}
            )
    return fx


def _render_call(call: str, n: int) -> str:
    """Размер известен при создании базы. Имя {{ENTRY}} подставит сборщик модуля."""
    return call.replace("{{N}}", str(n))


def _synth_perf_task(task_dir: Path, perf: dict, n: int, dest: Path) -> Path:
    """Собрать временный каталог задачи для замера: config_spec (копия) + растимые фикстуры +
    tests.bsl, подменённый на замерочный харнесс с perf.call."""
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    shutil.copy(task_dir / "config_spec.yaml", dest / "config_spec.yaml")
    if (task_dir / "task.yaml").exists():
        shutil.copy(task_dir / "task.yaml", dest / "task.yaml")
    fixtures = read_yaml(task_dir / "fixtures.yaml")
    grown = scale_fixtures(fixtures, n, perf["grow"])
    (dest / "fixtures.yaml").write_text(
        yaml.safe_dump(grown, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    harness = _PERF_HARNESS.format(call=_render_call(perf["call"], n))
    (dest / "tests.bsl").write_text(harness, encoding="utf-8")
    return dest


def _run_container(work_dir: Path) -> None:
    """Собрать базу и прогнать сессию замера с включённым (только на неё) техжурналом."""
    script = r"""
BIN="$(ls /opt/1cv8t/x86_64/*/1cv8t 2>/dev/null | head -1)"
rm -rf /work/ib /work/result.txt /work/techlog; mkdir -p /work/techlog
xvfb-run-1c "$BIN" CREATEINFOBASE "File=/work/ib;Locale=ru_RU;" >/dev/null 2>&1
xvfb-run-1c "$BIN" DESIGNER /IBConnectionString "File=/work/ib;" /LoadConfigFromFiles /work/run-cfg /Out /work/load.log >/dev/null 2>&1
xvfb-run-1c "$BIN" DESIGNER /IBConnectionString "File=/work/ib;" /UpdateDBCfg /Out /work/upd.log >/dev/null 2>&1
cp /work/logcfg.xml /opt/1cv8t/conf/logcfg.xml
timeout 120 xvfb-run-1c "$BIN" ENTERPRISE /IBConnectionString "File=/work/ib;" /C ПрогонТеста >/dev/null 2>&1
sleep 2
chmod -R a+rwX /work 2>/dev/null; true
"""
    run_container(
        ["-v", f"{work_dir}:/work", image_ref(), "bash", "-lc", script],
        prefix="operf",
        timeout=STEP_TIMEOUT_S * 3,
    )


def _parse_db_ops(work_dir: Path, size: int, candidate_marker: str = CAND_CONTEXT) -> DbOpsResult:
    res = DbOpsResult(size=size)
    rf = work_dir / "result.txt"
    res.result = rf.read_text(encoding="utf-8-sig", errors="replace").strip() if rf.exists() else ""
    res.ok = "PASSED=" in res.result
    logs = list((work_dir / "techlog").rglob("*.log"))
    if not logs:
        return DbOpsResult(size=size, unmeasured="techlog_missing", note=TECHLOG_EMPTY)
    reg_re = re.compile(r"FROM\s+(_AccumRg\w*|_InfoRg\w*|_AccRg\w*|_AccntRg\w*)")
    seen = False
    try:
        for path in logs:
            for name, block in events(path):
                if name not in ("SDBL", "DBV8DBEng"):
                    continue
                seen = True
                if name == "SDBL":
                    res.total_sdbl += 1
                if candidate_marker not in block:
                    continue
                data = fields(block)
                if not belongs_to(data.get("Context", ""), candidate_marker):
                    continue
                if name == "SDBL":
                    res.cand_sdbl += 1
                    continue
                res.cand_dbeng += 1
                hits = len(reg_re.findall(data.get("Sql", "")))
                res.cand_reg_reads += hits
                # Rows считает возвращённые приложению строки.
                rows = data.get("Rows", "")
                if rows.isdecimal():
                    res.cand_rows += int(rows)
                    if hits:
                        res.cand_reg_rows += int(rows)
    except OSError:
        seen = False
    if not seen:
        return DbOpsResult(size=size, unmeasured="techlog_missing", note=TECHLOG_EMPTY)
    if not res.ok:
        res.unmeasured = "execution_failed" if res.result else "no_result"
    return res


# Версия СМЫСЛА замера: поднимать руками, когда меняется то, что кладётся в базу
# (scale_fixtures, _synth_perf_task, LOGCFG) или как читается техжурнал (_parse_db_ops).
# Правки комментариев и соседних функций версию НЕ трогают.
#
# Почему руками, а не хешем исходника модуля. Первая версия ключа включала
# `Path(__file__).read_text()`, и кэш обнулялся от любой правки в файле, включая
# запятую в комментарии: 948 сохранённых замеров пропадали ни за что.
# Общие зависимости сборки учитывает assembly_inputs.
# Отсутствие техжурнала лишает замер свидетельств о работе с базой.
TECHLOG_EMPTY = "техжурнал пуст"

# ВЕРСИЮ ПОДНИМАТЬ, ТОЛЬКО ЕСЛИ СТАРЫЕ ЗАПИСИ СТАЛИ НЕВЕРНЫ. Расширение условия «что
# кладём в кэш» к ним не относится: формат тот же, а всё, что уже лежит, — успешные замеры,
# и они остаются правильными. Подняв версию на такой правке, я выбросил 948 посчитанных
# замеров и продлил пересчёт на часы. Ошибка стоила дороже самой правки.
PERF_CACHE_VERSION = "2"  # Context, Sql и Rows читаются как отдельные поля события.


def _perf_key(candidate_code: str, task_dir: Path, perf: dict, n: int, entry: str) -> str | None:
    """Ключ нагрузочного замера: код + файлы задачи + профиль + размер базы + версия сборки.

    Разбор кэшируется вместе с результатом, поэтому в ключ входит и версия смысла замера:
    техжурнал на больших размерах весит десятки мегабайт, хранить его целиком дороже,
    чем пересчитать при смене парсера.
    """
    try:
        # Старые замеры с буквальным {{N}} не подходят для вызова с числом.
        rendered = dict(perf)
        if "call" in rendered:
            rendered["call"] = _render_call(rendered["call"], n)
        parts = [
            PERF_CACHE_VERSION,
            candidate_code,
            entry,
            image_ref(),
            str(n),
            repr(sorted(rendered.items())),
        ]
        for name in ("config_spec.yaml", "fixtures.yaml", "tests.bsl"):
            path = task_dir / name
            parts.append(path.read_text(encoding="utf-8") if path.exists() else "")
        meta_path = task_dir / "task.yaml"
        task_meta = read_task_yaml(meta_path) if meta_path.exists() else {}
        if task_meta.get("candidate_object_document"):
            parts.append(task_meta["candidate_object_document"])
        parts.extend(
            assembly_inputs(task_dir, scale=lambda fx: scale_fixtures(fx, n, perf.get("grow", {})))
        )
        return measure_cache.key("onec_perf", *parts)
    except OSError:
        return None


def measure_db_ops(
    candidate_code: str,
    task_dir: Path,
    perf: dict,
    n: int,
    work_dir: Path,
    entry_patterns: list[str],
) -> DbOpsResult:
    """Замерить обращения кандидата к данным на базе размера n (техжурнал + атрибуция по Context)."""
    object_document = read_task_yaml(task_dir / "task.yaml").get("candidate_object_document")
    entry = detect_entry_point(candidate_code, entry_patterns, document=bool(object_document))
    if entry is None:
        return DbOpsResult(size=n, unmeasured="no_entry", note="не найдена точка входа кандидата")

    # Замер детерминирован по входу, а стоит он дороже всех прочих: поднимается база
    # растущего размера и пишется техжурнал. Без кэша каждый пересчёт правил (оси S, P, Q)
    # заново гонял 1С по всем 676 записям задач с perf.yaml — часы вместо минут.
    ckey = _perf_key(candidate_code, task_dir, perf, n, entry) if measure_cache.enabled() else None
    cached = measure_cache.get(ckey) if ckey else None
    if cached is not None and cached.get("ok"):
        return DbOpsResult(**cached)

    work_dir.mkdir(parents=True, exist_ok=True)
    empty = work_dir / "empty-cfg"
    cache = _empty_cfg_cache()
    if cache is None:
        return DbOpsResult(size=n, unmeasured="tool_unavailable", note="нет пустой конфы")
    shutil.copytree(cache, empty, dirs_exist_ok=True)
    synth = _synth_perf_task(task_dir, perf, n, work_dir / "perf-task")
    assemble_run_config(
        synth, candidate_code, entry, empty, work_dir / "run-cfg", result_path="/work/result.txt"
    )
    (work_dir / "logcfg.xml").write_text(LOGCFG, encoding="utf-8")
    try:
        _run_container(work_dir)
    except subprocess.TimeoutExpired:
        return DbOpsResult(size=n, unmeasured="timeout", note="истёк лимит времени контейнера")
    candidate_marker = module_marker(object_document)
    res = _parse_db_ops(work_dir, n, candidate_marker)
    # Без завершённого сценария причину сбоя нельзя надёжно установить.
    # Повторный запуск должен заново получить недостающий замер.
    if ckey and res.ok:
        measure_cache.put(ckey, res.model_dump())
    return res


# ─────────────────────────────────────────────────────────────────────────────
# Форк-патч под Windows: замер O на нативной 1С (PRISM_ONEC_RUNNER=win).
# Меняется только доставка: профиль техжурнала и разбор остаются апстримовыми.
# ─────────────────────────────────────────────────────────────────────────────

from harness.execute.onec import runner as _runner  # noqa: E402

if getattr(_runner, "NATIVE_MODE", False):
    from harness.execute.onec import runner_win as _runner_win

    _run_container = _runner_win.perf_container
    _assemble_upstream = assemble_run_config

    def assemble_run_config(
        task_dir: Path,
        candidate_code: str,
        entry: str,
        empty_cfg: Path,
        out_cfg: Path,
        result_path: str = "/work/result.txt",
    ) -> None:
        if result_path == "/work/result.txt":
            result_path = str(Path(out_cfg).parent / "result.txt")
        return _assemble_upstream(
            task_dir, candidate_code, entry, empty_cfg, out_cfg, result_path=result_path
        )
