/* ============================================================
   PRISM web — сборка данных лидерборда + генераций.
   Источник правды — results/ бенчмарка. Здесь только проекция:
     · results/auto/<release>/*_auto_l1.json    → оценки S/M/O/P/Q
     · results/archive/<release>/experiment_*.json      → код, который писали модели
     · generation/{models,pricing}.yaml → имя, вендор, цена
   На выходе (всё статическое, бэкенда нет):
     · src/data/leaderboard.json          — таблица (грузится сразу)
     · public/data/gen/<model>.json       — код по задачам (ленивая подгрузка)
   Код подсвечивается Shiki на БИЛДЕ (grammar BSL ниже) — на клиенте Shiki нет.
   ============================================================ */
import fs from 'node:fs';
import path from 'node:path';
import { execFile, execSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import yaml from 'js-yaml';
import { highlightAs } from './highlight.mjs';
import { reasoningSummary } from './reasoning.mjs';

import { countBslTests } from './test-count.mjs';
import { officialRows, summaryRows } from './official.mjs';
const HERE = path.dirname(fileURLToPath(import.meta.url)); // web/scripts
const REPO = path.resolve(HERE, '..', '..'); // корень prism/
const AUTO = path.join(REPO, 'results', 'auto');
const RESULTS = path.join(REPO, 'results');
const WEB = path.join(HERE, '..');

const readJSON = (p) => JSON.parse(fs.readFileSync(p, 'utf8'));
const readYAML = (p) => yaml.load(fs.readFileSync(p, 'utf8'));

// --- каталог моделей (имя → id, вендор) и цены (id → тариф)
const registries = Object.fromEntries(['models', 'providers', 'routes'].map(key =>
  [key, readYAML(path.join(REPO, 'generation', key + '.yaml'))[key]]));
const tariffs = readYAML(path.join(REPO, 'generation', 'pricing.yaml')).prices;

const VENDOR = {
  anthropic: 'Anthropic', openai: 'OpenAI', google: 'Google', deepseek: 'DeepSeek',
  alibaba: 'Alibaba', zhipu: 'Zhipu', yandex: 'Yandex', sber: 'Sber',
  xai: 'xAI', xiaomi: 'Xiaomi', minimax: 'MiniMax', moonshot: 'Moonshot', meta: 'Meta', mistral: 'Mistral',
};
// незнакомый вендор — хотя бы с заглавной, а не сырой id вроде «xai»
const vendorName = (v) => VENDOR[v] || (v ? v[0].toUpperCase() + v.slice(1) : '');

// Те же результаты и те же правила агрегации, что у prism leaderboard.
const defaults = readYAML(path.join(REPO, 'releases/config/defaults.yaml'));
const legacy = defaults.legacy_release;
const expFile = cat => tables[cat].generation;
const r1 = (v) => (v == null ? null : Math.round(v * 10) / 10);
const r2 = (v) => (v == null ? null : Math.round(v * 100) / 100);
// класс роста как настоящая формула: N в степени p, надстрочными знаками (юникод —
// чтобы читалось и в тексте, и в SVG-экспорте). 1.0 → N¹, 1.5 → N¹·⁵, 0 → N⁰.
const SUP = { 0: '⁰', 1: '¹', 2: '²', 3: '³', 4: '⁴', 5: '⁵', 6: '⁶', 7: '⁷', 8: '⁸', 9: '⁹', '.': '·', '-': '⁻' };
const powN = (p) => (p == null ? '' : 'N' + [...String(p)].map((c) => SUP[c] ?? c).join(''));
// формула для показа: округляем до 0.1 и зажимаем отрицательную степень к N⁰ (небольшой минус —
// это шум замера на плоском/оптимальном решении, «операции не растут», а не «убывают»).
const growF = (v) => powN(v == null ? null : Math.max(0, r1(v)));
const slug = (s) => s.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
const taskNum = (id) => parseInt(String(id).replace(/\D/g, ''), 10) || 0;

// B-задачи с нагрузочным замером O (есть perf.yaml) — у них O мерится ИСПОЛНЕНИЕМ,
// а не статикой; вердикт по O формулируется иначе.
const PERF_B = new Set(
  fs.readdirSync(path.join(REPO, 'tasks', 'prism-1', '1.0', 'category_b'))
    .filter((d) => fs.existsSync(path.join(REPO, 'tasks', 'prism-1', '1.0', 'category_b', d, 'perf.yaml')))
    .map((d) => d.split('_')[0]),
);
// коды perf/арх-антипаттернов BSL LS → человеческое имя (для оси O статикой)
const ANTI = {
  CreateQueryInCycle: 'запрос в цикле', VirtualTableCallWithoutParameters: 'ВТ без параметров',
  JoinWithVirtualTable: 'соединение с виртуальной таблицей', JoinWithSubQuery: 'соединение с подзапросом',
  QueryNestedFieldsByDot: 'поля через точку в запросе', SelectTopWithoutOrderBy: 'ПЕРВЫЕ без сортировки',
  LogicalOrInTheWhereSectionOfQuery: 'ИЛИ в условии ГДЕ', RefOveruse: 'лишние обращения .Ссылка',
  DeprecatedCurrentDate: 'устаревший ТекущаяДата',
};
const plural = (n, a, b, c) => {
  const nn = Math.abs(n) % 100, n1 = nn % 10;
  if (nn > 10 && nn < 20) return c;
  if (n1 > 1 && n1 < 5) return b;
  if (n1 === 1) return a;
  return c;
};

/* ---- 1. Оценки: агрегат по модели + срез по (модель, задача) ----
   Агрегация попыток выполняется в том же модуле, что и `prism leaderboard`. */
const manifest = readYAML(path.join(REPO, 'releases/prism-1.1-1226.yaml'));
const openSpecs = manifest.tasks.map(dir => {
  const base = path.join(REPO, dir);
  const file = path.join(base, 'task.yaml');
  if (path.dirname(base) !== path.join(REPO, 'tasks', manifest.family, manifest.version) || fs.realpathSync(file) !== file)
    throw Error('Недопустимый путь открытой задачи');
  return readYAML(file);
});
const openIds = new Set(openSpecs.map(task => task.id));
if (openIds.size !== openSpecs.length) throw Error('Повтор идентификатора открытой задачи');
// Явно закрываем stdin после отправки каталога — Python читает JSON до EOF.
const tables = JSON.parse(await new Promise((resolve, reject) => {
  const child = execFile(process.env.PYTHON || 'python3', ['-m', 'harness.report.web'],
    { cwd: REPO, encoding: 'utf8' }, (error, stdout) => error ? reject(error) : resolve(stdout));
  child.stdin.on('error', reject);
  child.stdin.end(JSON.stringify({ legacy, catalog: registries }));
}));
const catalog = tables.entries;
const byName = {};
const pricing = {};
for (const m of Object.values(catalog)) {
  byName[m.name] = m;
  pricing[m.id] = tariffs[m.model_key + '@' + m.provider];
}
const channels = new Map();
function loadAuto(cat) {
  const {exp,auto,summary} = tables[cat];
  const perTask = {};
  for (const t of readJSON(path.join(AUTO,auto)).tasks) {
    const channel = t.route?.provider;
    const sources = channels.get(t.model_name) || new Set();
    sources.add(channel ? registries.providers[channel]?.name || channel : null);
    channels.set(t.model_name, sources);
    const byId = perTask[t.model_name] ||= {};
    byId[t.task_id] = Object.fromEntries(t.runs.map((r,i) => [r.run_index ?? i, r]));
  }
  return {exp,summary,perTask};
}

const A = loadAuto('A');
const B = loadAuto('B');

/* ---- 2. Код: код, который писали модели (из рулона эксперимента) ---- */
function extractCode(resp) {
  if (!resp) return '';
  // язык-тег фенса может быть любым, включая кириллический «1с» — берём всё до конца строки
  const m = resp.match(/```[^\n]*\r?\n([\s\S]*?)```/);
  return (m ? m[1] : resp).trim();
}
function loadExperiment(cat) {
  const d = readJSON(path.join(RESULTS, expFile(cat)));
  const byModel = {}; // name → [{taskId, taskName, code}]
  for (const t of d.task_results) {
    for (const [i,r] of t.runs.entries()) {
      const code = extractCode(r.response);
      (byModel[t.model_name] ||= []).push({
        taskId: t.task_id, runIndex: r.run_index ?? i,
        taskName: t.task_name,
        code,
        meta: (() => {
          // Условия генерации хранятся в самой записи прогона (провенанс, добавленный в
          // волне 0 аудита). Без них по числам нельзя судить: ответ под потолком 4096 и ответ
          // под 65536 получены в разных условиях, а кэш и рассуждение объясняют цену и время.
          return {
            tokens: t.runs.length === 1 ? t.total_tokens || 0 : (r.tokens_input||0)+(r.tokens_output||0)+(r.context_tokens_input||0)+(r.context_tokens_output||0),
            tokensOut: r.tokens_output || 0, // нужно для честной (по выходу) стоимости прогона
            tokensIn: r.tokens_input || 0,
            tokensCached: r.tokens_cached || 0,
            tokensCacheWrite: r.tokens_cache_write || 0,
            tokensReasoning: r.tokens_reasoning || 0,
            reasoningEffort: r.reasoning_effort || '',
            maxTokens: r.max_tokens ?? null,
            temperature: r.temperature ?? null,
            seed: r.seed ?? null,
            finishReason: r.finish_reason || '',
            generatedAt: r.generated_at || '',
            provenance: r.provenance || '',
            responseHash: (r.response_hash || '').slice(0, 12),
            cost: t.runs.length === 1 ? t.total_cost || 0 : (r.cost_total||0)+(r.context_cost||0),
            time: r.elapsed_time ?? t.avg_time ?? 0,
            contextLoaded: !!t.context_loaded,
            contextObjects: (t.context_objects || []).map(String),
          };
        })(),
      });
    }
  }
  return byModel;
}
const expA = loadExperiment('A');
const expB = loadExperiment('B');

/* ---- 3. Подсветка BSL (Shiki, на билде). Компактная грамматика: ---- */
const highlight = (code) => highlightAs(code, 'bsl');

/* ---- 4. Сборка моделей для таблицы ---- */
const RUB = readJSON(path.join(REPO, 'generation', 'currency.json')).rub_per_usd;
const costOf = (id) => {
  const p = pricing[id];
  if (!p) return '—';
  return `${Math.round(((p.input + p.output) / 2) * RUB)} ₽/1M`; // средняя цена за 1 млн токенов
};
// то же число без форматирования — для фильтра по цене на витрине
const costNum = (id) => {
  const p = pricing[id];
  return p ? Math.round(((p.input + p.output) / 2) * RUB) : null;
};

/* Экономика прогона по модели: суммарные токены, ср. время на задачу и стоимость
   ВСЕГО прогона (A+B). Стоимость считаем по тарифу × фактическим токенам с разделением
   вход/выход — иначе модели с дорогим выходом (reasoning) выглядели бы дешевле, чем есть.
   Стоимость в результатах прогона храним как ОЦЕНКУ (pricing.yaml — снимок тарифов). */
function econOf(name, id) {
  const tasks = [...(expA[name] || []), ...(expB[name] || [])];
  if (!tasks.length) return {};
  let tokIn = 0, tokOut = 0, tokTot = 0, timeSum = 0, n = 0;
  for (const t of tasks) {
    const m = t.meta || {};
    tokTot += m.tokens || 0;
    tokOut += m.tokensOut || 0;
    tokIn += Math.max(0, (m.tokens || 0) - (m.tokensOut || 0));
    if (m.time) { timeSum += m.time; n += 1; }
  }
  const p = pricing[id];
  const runCost = p ? (tokIn * p.input + tokOut * p.output) / 1e6 : null;
  const genCount = tasks.length; // число генераций (задач A+B) в прогоне модели
  return {
    runCost: runCost == null ? null : Math.round(runCost * 1000) / 1000,
    // цена ОДНОЙ генерации = стоимость полного прогона ÷ число генераций (понятнее юзеру, чем «прогон»)
    genCost: runCost == null ? null : Math.round((runCost / genCount) * 1e5) / 1e5,
    genCount,
    priceIn: p ? p.input : null,
    priceOut: p ? p.output : null,
    tokensOut: tokOut,
    tokensTotal: tokTot,
    // токенов на одну генерацию (вход+выход) — метрика экономичности, НЕ зависит от тарифа
    tokPerGen: genCount ? Math.round(tokTot / genCount) : null,
    avgTime: n ? Math.round((timeSum / n) * 10) / 10 : null,
  };
}

function categoryView(summary) {
  if (!summary) return null;
  const {Q,taskCount,...view} = summary;
  return view;
}
const names = new Set([...Object.keys(A.summary), ...Object.keys(B.summary)]);
const models = [...names].map((name) => {
  const a = A.summary[name];
  const b = B.summary[name];
  const meta = byName[name] || {};
  const qOverall = tables.overall[name];
  return {
    id: slug(name),
    name,
    reasoning: reasoningSummary([...(expA[name] || []), ...(expB[name] || [])].map(r => r.meta.reasoningEffort)),
    provider: channels.get(name)?.has(null) ? null : [...(channels.get(name) || [])].join(' · '),
    vendor: meta.vendor || '',
    family: vendorName(meta.vendor),
    released: meta.released || '',
    weights: meta.weights || '', // open | proprietary — фильтр «открытая/закрытая» на витрине

    cost: costOf(meta.id),
    costRub: costNum(meta.id),
    econ: econOf(name, meta.id),
    A: categoryView(a),
    B: categoryView(b),
    axesDone: (a?.axesDone || 0) + (b?.axesDone || 0),
    axesTotal: (a?.axesTotal || 0) + (b?.axesTotal || 0),
    qA: a?.Q ?? null,
    qB: b?.Q ?? null,
    qOverall,
    rank: tables.ranks[name] ?? null,
    verified: false,
  };
});

/* ---- 4b. Обогащаем виды лидерборда из site_data.json (эмитит `prism docs`) ----
   Те же расчёты, что в CLI: ± погрешность, доля решённых, воронка исходов,
   срез по навыкам (M) / платформе (P). Нет файла → только overall (выше). */
let profileCols = { A: [], B: [] };
let tagLabels = {};
function autoFile(release, name) {
  const file = path.join(AUTO, release, name);
  return fs.existsSync(file) ? file : path.join(AUTO, name);
}
const sdPath = autoFile(legacy, 'site_data.json');
if (fs.existsSync(sdPath)) {
  const sd = readJSON(sdPath);
  profileCols = sd.profileCols || profileCols;
  tagLabels = sd.tagLabels || {};
  const sdByName = Object.fromEntries(sd.models.map((m) => [m.name, m]));
  for (const m of models) {
    const s = sdByName[m.name];
    if (!s) continue;
    for (const cat of ['A', 'B']) {
      if (m[cat] && s[cat]) {
        const current = tables[cat].summary[m.name];
        // Не приклеивать к выбранной оценке воронку от другого эксперимента.
        if (s[cat].funnel?.n !== current.attempts || Math.abs(s[cat].Q - current.Q) > 0.005001) continue;
        m[cat].margin = s[cat].margin == null ? null : r1(s[cat].margin);
        m[cat].funnel = s[cat].funnel;
        m[cat].profile = s[cat].profile;
      }
    }
  }
} else {
  console.warn('  ! results/auto/<release>/site_data.json не найден — запусти `prism docs` для funnel/profile');
}

/* ---- 5. Per-model файлы генераций (ленивая подгрузка по клику) ---- */
// Каталог НЕ сносим целиком (иначе работающий dev-сервер Vite теряет его из виду и
// отдаёт 404 на свежие файлы) — обновляем на месте, лишние подчищаем после записи.
const GEN_DIR = path.join(WEB, 'public', 'data', 'gen');
fs.mkdirSync(GEN_DIR, { recursive: true });

const pick = (s) => (s == null ? null : r1(s)); // оси задачи — к одному знаку

/* Ошибки компиляции с МЕСТОМ (строка) и текстом. A: из OneScript (M.errors —
   «Error in line 7,21 / Expecting symbol: Equal»); B: компилятор 1С (M.compile_errors +
   строки M.compile_error_lines). Возвращает «строка N · текст», человекочитаемо. */
// Перевод частых сообщений компилятора (OneScript — по-английски) на человеческий русский.
const SYM = {
  Equal: '«=»', Plus: '«+»', Semicolon: '«;»', Comma: '«,»', In: '«Из»', Do: '«Цикл»',
  Then: '«Тогда»', EndDo: '«КонецЦикла»', EndIf: '«КонецЕсли»', EndFunction: '«КонецФункции»',
  RoundBracketClose: '«)»', RoundBracketOpen: '«(»', SquareBracketClose: '«]»',
};
const ruMsg = (m) => String(m)
  .replace(/Expecting symbol:\s*([A-Za-z]+)/i, (_, s) => `ожидается ${SYM[s] || `«${s}»`}`)
  .replace(/Identifier expecting/i, 'ожидается имя (идентификатор)')
  .replace(/Expression syntax error/i, 'ошибка в выражении')
  .replace(/Unexpected/i, 'неожиданный оператор');

function compileErrors(cat, detail) {
  const M = detail.M || {};
  const out = [];
  if (cat === 'B') {
    const msgs = M.compile_errors || [], lines = M.compile_error_lines || [];
    msgs.forEach((m, i) => out.push(lines[i] != null ? `строка ${lines[i]} · ${ruMsg(m)}` : ruMsg(m)));
  } else {
    for (const e of M.errors || []) {
      const mm = String(e).match(/Error in line\s+(\d+)(?:,\d+)?\s*\/\s*([^}]+)/);
      out.push(mm ? `строка ${mm[1]} · ${ruMsg(mm[2].trim())}`
        : ruMsg(String(e).replace(/^compile_error:\s*/, '').replace(/\{Модуль[^/]*\/\s*/, '').replace(/\}\s*$/, '').trim()));
    }
  }
  return out.filter(Boolean);
}

/* Номера строк ошибок в коде кандидата — чтобы подсветить их в панели кода.
   A: OneScript «Error in line N»; B: строки компилятора 1С + лог «…Модуль(N)». */
function errLines(cat, detail) {
  const M = detail.M || {}, set = new Set();
  (M.compile_error_lines || []).forEach((n) => Number.isFinite(n) && set.add(n));
  const scan = (s) => {
    const str = String(s);
    let m; const re1 = /Error in line\s+(\d+)/g, re2 = /Модуль\((\d+)/g;
    while ((m = re1.exec(str))) set.add(+m[1]);
    while ((m = re2.exec(str))) set.add(+m[1]);
  };
  (M.errors || []).forEach(scan);
  if (M.log) scan(M.log);
  return [...set].filter((n) => n > 0).sort((a, b) => a - b);
}

/* Ошибки выполнения запроса. У Запрос.Выполнить() аргументов нет: сообщение
   «Ошибка при вызове метода контекста (Выполнить): <причина>» значит, что платформа не смогла
   выполнить ТЕКСТ запроса, а причина стоит после двоеточия. Витрина раньше писала «неверные
   аргументы» и отбрасывала её, хотя в категории B это самый массовый провал. */
const VT_RESOURCE_SUFFIX = {
  Остатки: (f) => `«${f}Остаток»`,
  Обороты: (f) => `«${f}Оборот»`,
  ОстаткиИОбороты: (f) => `«${f}НачальныйОстаток», «${f}Оборот» или «${f}КонечныйОстаток»`,
};
// однозначные опечатки ключевых слов запроса, которые встречаются у моделей
const QUERY_KEYWORD_FIX = { УБЫВАНИЕ: 'УБЫВ', ВОЗРАСТАНИЕ: 'ВОЗР', ГРУППИРОВАТЬ: 'СГРУППИРОВАТЬ' };
const lowerFirst = (t) => t.charAt(0).toLowerCase() + t.slice(1);

// Регистры накопления задачи и их ресурсы — из tasks/prism-1/1.0/category_b/<id>_*/config_spec.yaml.
// Подсказка про суффикс даётся только если поле и правда ресурс: иначе модель выдумала поле,
// и совет «допиши Остаток» был бы враньём. У бухгалтерских регистров ресурсы в схеме не
// перечислены — для них подсказки нет.
const schemaCache = new Map();
function registerResources(taskId) {
  if (!taskId) return new Map();
  if (schemaCache.has(taskId)) return schemaCache.get(taskId);
  const regs = new Map();
  const base = path.join(REPO, 'tasks', 'prism-1', '1.0', 'category_b');
  const dir = fs.existsSync(base) && fs.readdirSync(base).find((d) => d.startsWith(`${taskId}_`));
  const cfg = dir && path.join(base, dir, 'config_spec.yaml');
  if (cfg && fs.existsSync(cfg)) {
    for (const [name, body] of Object.entries(readYAML(cfg)?.accumulation_registers || {}))
      regs.set(name, new Set(Object.keys(body?.resources || {})));
  }
  schemaCache.set(taskId, regs);
  return regs;
}

function queryErrorFrom(msg, taskId) {
  const m = String(msg).match(/вызове метода контекста\s*\((Выполнить|ВыполнитьПакет)\)\s*:?\s*([\s\S]*)$/i);
  if (!m) return null;
  const tail = m[2].replace(/\{\(\d+,\s*\d+\)\}:\s*/g, '');
  const reason = tail.split('<<?>>')[0].split('\n')[0].trim(); // текст после «<<?>>» — кусок запроса, не причина
  let r;
  if (!reason) return 'запрос не выполнился: ошибка в тексте запроса';
  if ((r = reason.match(/^Поле не найдено\s*"([^"]+)"/i))) {
    const dot = r[1].lastIndexOf('.');
    const table = dot > 0 ? r[1].slice(0, dot) : '';
    const field = r[1].slice(dot + 1);
    const vt = table.match(/(ОстаткиИОбороты|Остатки|Обороты)$/);
    if (vt && !/(Остаток|Оборот|Приход|Расход)$/.test(field)) {
      const regs = registerResources(taskId);
      // «ТоварыНаСкладахОстатки» → регистр «ТоварыНаСкладах»; у псевдонима вроде «Остатки» регистра нет
      const reg = table.slice(0, vt.index).split('.').pop();
      const suffixHint = `в запросе нет поля «${r[1]}»: у виртуальной таблицы .${vt[1]} ресурсы пишутся с суффиксом, ${VT_RESOURCE_SUFFIX[vt[1]](field)}`;
      if (regs.has(reg)) {
        if (regs.get(reg).has(field)) return suffixHint;
        return `в регистре «${reg}» нет поля «${field}»: имя выдуманное`;
      }
      // регистр скрыт за псевдонимом — подсказка верна, только если поле ресурс какого-то регистра задачи
      if ([...regs.values()].some((res) => res.has(field))) return suffixHint;
    }
    return `в запросе нет поля «${r[1]}»: имя поля неверное или выдуманное`;
  }
  if ((r = reason.match(/^Таблица не найдена\s*"([^"]+)"/i)))
    return `в запросе таблица «${r[1]}», которой нет в конфигурации`;
  if ((r = reason.match(/^Неоднозначное поле\s*"([^"]+)"/i)))
    return `поле «${r[1]}» есть в нескольких таблицах запроса: не указано, из какой его брать`;
  if ((r = reason.match(/^Неверные параметры\s*"([^"]+)"/i))) {
    if (/^(И|ИЛИ)$/i.test(r[1]))
      return 'неверные параметры виртуальной таблицы: они перечисляются через запятую, а не через «И»';
    if (r[1].includes('.')) return `неверные параметры виртуальной таблицы «${r[1]}»`;
    return `параметр «&${r[1]}» использован в запросе недопустимо`;
  }
  if (/^Содержимое объекта данных может быть/i.test(reason))
    return 'таблица значений из параметра выбрана напрямую: её можно только поместить во временную таблицу';
  if ((r = reason.match(/^Синтаксическая ошибка(?:\s*"([^"]*)")?/i))) {
    const word = (r[1] || '').replace(/^\|/, '').trim();
    const fix = QUERY_KEYWORD_FIX[word.toUpperCase()];
    if (fix) return `синтаксическая ошибка в запросе: «${word}» вместо «${fix}»`;
    return `синтаксическая ошибка в тексте запроса${word ? ` у «${word}»` : ''}`;
  }
  return `запрос не выполнился: ${lowerFirst(reason)}`;
}

/* Человеческий перевод рантайм-ошибок 1С — чтобы было ясно, это код модели или тест.
   «Метод объекта не обнаружен (X)»: тест зовёт КодКандидата.X (X — обнаруженная точка входа),
   а 1С её не видит как метод модуля → функция НЕ экспортирована (забыт «Экспорт») или названа иначе.
   Это всегда ошибка кода модели, не теста. */
function humanizeBError(msg, mod, taskId) {
  const s = String(msg).trim();
  const query = queryErrorFrom(s, taskId); // раньше остальных: «Неверные параметры» ниже иначе перехватит хвост
  if (query) return query;
  let m;
  if ((m = s.match(/Метод объекта не обнаружен\s*\(([^)]+)\)/i))) {
    // Тесты.Модуль → тест не смог позвать точку входа (не экспортирована); КодКандидата.Модуль →
    // кандидат сам вызвал несуществующий метод у объекта (напр. .Выбрать() у Неопределено) — баг кода.
    if (mod === 'Тесты')
      return `функция «${m[1]}» не вызывается извне — не экспортирована (нет «Экспорт») или названа иначе`;
    return `метод «${m[1]}» не найден — вызван у неподходящего значения (напр. у Неопределено или не того типа)`;
  }
  if ((m = s.match(/Поле объекта не обнаружено?\s*\(([^)]+)\)/i)))
    return `обращение к несуществующему полю/объекту «${m[1]}» — выдуманные метаданные`;
  if ((m = s.match(/Неверные параметры\s*"([^"]+)"/i)))
    return `неверные параметры виртуальной таблицы «${m[1]}» в запросе`;
  if ((m = s.match(/вызове конструктора\s*\(([^)]+)\):\s*Несоответствие типов\s*\(параметр номер\s*'?(\d+)'?\)/i)))
    return `неверный тип параметра ${m[2]} при создании «${m[1]}»`;
  if ((m = s.match(/вызове метода контекста\s*\(([^)]+)\):\s*Несоответствие типов\s*\(параметр номер\s*'?(\d+)'?\)/i)))
    return `неверный тип параметра ${m[2]} в вызове «${m[1]}»`;
  if ((m = s.match(/вызове конструктора\s*\(([^)]+)\)/i)))
    return `ошибка при создании объекта «${m[1]}» — неверные аргументы`;
  if ((m = s.match(/вызове метода контекста\s*\(([^)]+)\)/i)))
    return `ошибка при вызове «${m[1]}» — неверные аргументы`;
  if ((m = s.match(/Значение не является значением объектного типа\s*\(([^)]+)?\)?/i)))
    return `обращение как к объекту к неподходящему значению${m[1] ? ` («${m[1]}»)` : ''}`;
  // почистить остаточный шум: позиция {(N, N)}: и указатель запроса <<?>>…
  return s.replace(/\{\(\d+,\s*\d+\)\}:\s*/g, '').replace(/\s*<<\?>>[\s\S]*$/, '').trim();
}

/* Разобрать M.log категории B по тестам: «тест1 ИСКЛЮЧЕНИЕ: {…Тесты.Модуль(68)}: сообщение; тест2 …».
   Схлопываем одинаковые сообщения (три теста упали одинаково → одна строка), переводим на человеческий,
   отмечаем, упало ли ВНУТРИ кода модели (КодКандидата → есть строка кода) или на вызове из теста. */
function parseBLog(log, taskId) {
  if (!log) return { items: [], cause: null };
  const parts = String(log).split(/;+/).map((x) => x.trim()).filter(Boolean);
  const groups = new Map();
  let cause = null;
  for (const p of parts) {
    const m = p.match(/тест\s*(\d+)[^{]*\{[^}]*\.(КодКандидата|Тесты)\.Модул[ья]?\((\d+)\)\}\s*:?\s*(.+)$/i);
    let test = null, mod = null, line = null, raw = p;
    if (m) { test = +m[1]; mod = m[2]; line = +m[3]; raw = m[4].trim(); }
    const human = humanizeBError(raw, mod, taskId);
    if (/не вызывается извне/.test(human)) cause = 'entry';
    if (!groups.has(human)) groups.set(human, { human, tests: new Set(), inCand: mod === 'КодКандидата', line });
    if (test != null) groups.get(human).tests.add(test);
  }
  const items = [];
  for (const g of groups.values()) {
    const ts = [...g.tests].sort((a, b) => a - b);
    const where = !ts.length ? '' : ts.length >= 3 ? `тесты ${ts[0]}–${ts[ts.length - 1]}` : `тест ${ts.join(', ')}`;
    const src = g.inCand ? ` — в коде модели, строка ${g.line}` : '';
    items.push(`${where ? where + ': ' : ''}${g.human}${src}`);
  }
  return { items, cause };
}

/* Человеческий перевод рантайм-ошибок категории A (OneScript). Частый случай: модель применила
   платформенный тип (Запрос, РегистрыСведений…) в алгоритмической задаче — в OneScript его нет. */
function humanizeAMsg(msg) {
  const s = String(msg);
  let m;
  if ((m = s.match(/Type is not defined\s*\(([^)]+)\)/i)))
    return `применён тип «${m[1]}» — платформенный объект 1С, недоступный в алгоритмической задаче (чистый язык, без платформы)`;
  if ((m = s.match(/Method not found\s*\(([^)]+)\)/i)))
    return `метод «${m[1]}» не найден`;
  if ((m = s.match(/Variable not defined\s*\(([^)]+)\)/i)))
    return `переменная «${m[1]}» не определена`;
  if (/Invalid type of argument/i.test(s)) return 'неверный тип аргумента';
  if (/Division by zero|Деление на ноль/i.test(s)) return 'деление на ноль';
  if (/out of bound|за пределами|индекс/i.test(s)) return 'выход за границы массива или строки';
  return ruMsg(s);
}

/* Разобрать ошибки исполнения A (OneScript): «PRISM_ERR N {Модуль …cand.test.os / Error in line: L / MSG}».
   Достаём строку и текст, переводим, схлопываем дубли по тестам. Возвращаем причину для пояснения. */
function parseALog(errors) {
  const groups = new Map();
  let cause = null;
  for (const e of errors || []) {
    const s = (typeof e === 'string' ? e : JSON.stringify(e)).trim();
    if (!s || s === '{}' || s === '""') continue;
    const mm = s.match(/Error in line:?\s*(\d+)(?:,\d+)?\s*\/\s*([^}]+)/);
    let line = null, raw = s;
    if (mm) { line = Number(mm[1]); raw = mm[2].trim(); }
    const human = humanizeAMsg(raw);
    if (/платформенный объект/.test(human)) cause = 'platform-type';
    const key = `${human}|${line || ''}`;
    if (!groups.has(key)) groups.set(key, { human, line });
  }
  const items = [...groups.values()].map((g) => (g.line ? `строка ${g.line} · ${g.human}` : g.human));
  return { items, cause };
}

/* Диагностика задачи: что и где упало (исход + трейсбеки из auto_l1 detail).
   Исход — упрощённо для показа (агрегатная воронка считается харнессом). */
function diagnose(cat, detail, taskId) {
  const s = detail.S || {};
  const m = detail.M || {};
  const errors = [];
  const push = (arr) => {
    for (const e of arr || []) {
      const t = (typeof e === 'string' ? e : JSON.stringify(e)).trim();
      if (t && t !== '{}' && t !== '""') errors.push(t);
    }
  };
  const tests = { passed: m.passed ?? null, total: m.total ?? null };
  let outcome = 'unknown';
  let cause = null; // 'entry' — точка входа не найдена/не экспортирована (пояснение на витрине)
  if (cat === 'B') {
    if (m.status === 'candidate_error') { outcome = 'compile'; push(compileErrors('B', detail)); }
    else if (m.status === 'no_entry') {
      outcome = 'runtime'; cause = 'entry';
      errors.push('точка входа не найдена — модель не создала ожидаемую функцию или не экспортировала её');
    }
    else if ((m.total || 0) === 0 || (m.passed || 0) < (m.total || 0)) {
      const parsed = parseBLog(m.log, taskId);
      cause = parsed.cause;
      parsed.items.forEach((e) => errors.push(e));
      // платформенные маркеры / компиляцию добавляем ТОЛЬКО если разбор лога пуст — иначе дублируют
      if (!parsed.items.length) {
        (m.platform_errors || []).forEach((e) => errors.push(humanizeBError(e, undefined, taskId)));
        if (!(m.platform_errors || []).length) push(m.compile_errors);
      }
      outcome = (parsed.items.length || m.platform_errors?.length || m.platform_error_tests?.length) ? 'runtime' : 'wrong';
    } else outcome = 'solved';
  } else {
    if ((s.root_causes || 0) > 0) { outcome = 'compile'; push(compileErrors('A', detail)); }
    else if (!(m.executed && m.entry_point != null)) {
      outcome = 'runtime';
      const p = parseALog(m.errors); cause = p.cause; p.items.forEach((e) => errors.push(e));
    } else if ((m.total || 0) === 0 || (m.passed || 0) < (m.total || 0)) {
      const p = parseALog(m.errors); cause = p.cause;
      outcome = p.items.length ? 'runtime' : 'wrong';
      p.items.forEach((e) => errors.push(e));
    } else outcome = 'solved';
  }
  // какие тесты упали (кат. A): в ошибках «PRISM_ERR N» — N это 0-based индекс теста
  let failedIdx = null;
  if (cat === 'A') {
    const idx = new Set();
    for (const e of m.errors || []) { const mm = String(e).match(/PRISM_ERR\s+(\d+)/); if (mm) idx.add(Number(mm[1])); }
    failedIdx = [...idx].sort((a, b) => a - b);
  }
  return { outcome, tests, errors: [...new Set(errors)].slice(0, 6), cause, failedIdx };
}

/* Разбор оценки: по каждой оси — балл, человеческая причина, конкретная метрика, тег
   (full | warn | minus | na). Аргументирует, ЗА ЧТО балл, прямо из auto_l1 detail.
   Единица работы оси O категории B: perf-задачи мерятся исполнением (набором vs цикл),
   прочие — статикой (конкретный антипаттерн из detail.O.codes). */
function breakdown(cat, taskId, scores, detail) {
  const S = detail.S || {}, M = detail.M || {}, O = detail.O || {}, P = detail.P || {};
  const isPerf = cat === 'B' && PERF_B.has(taskId);
  const out = [];
  const add = (ax, score, head, metric, tag) =>
    out.push({ ax, score: score == null ? null : r1(score), head, metric, tag });

  // S — компилируется ли модуль
  const rc = S.root_causes ?? 0;
  if (rc === 0) add('S', scores.S, 'Компилируется без ошибок', 'синтаксис модуля чистый', 'full');
  else {
    // счёт берём из показываемых ошибок (не из кластеров BSL LS — иначе «2 ошибки, а видно одну»)
    const ce = compileErrors(cat, detail);
    const metric = (ce[0] || 'разбор модуля с ошибками') + (ce.length > 1 ? ` · и ещё ${ce.length - 1}` : '');
    add('S', scores.S, 'Не компилируется', metric, 'minus');
  }

  // M — верный ли ответ (исполнение скрытых тестов)
  const st = M.status, pd = M.passed, tt = M.total;
  if (cat === 'B' && st === 'candidate_error')
    // Почему здесь ноль, а у соседних осей «не измерено». Ось M и есть то место, где
    // фиксируется «код не работает»: тесты не прошли, и причина в самом коде. Оси O и P
    // мерили бы другое (цену и обращения к метаданным), и про них свидетельства нет.
    add('M', scores.M, 'Код не исполнился',
      'модуль не скомпилировался, ни один тест не прошёл · ноль здесь про неработающий код, а не про пропущенную проверку', 'minus');
  else if (tt > 0 && pd === tt)
    add('M', scores.M, 'Все скрытые тесты пройдены', `${pd}/${tt} проверок дали верный ответ`, 'full');
  else if (tt > 0 && pd > 0)
    add('M', scores.M, 'Часть тестов не пройдена', `${pd}/${tt} верны · балл = доля × 10`, 'warn');
  else {
    // Ноль пройденных тестов бывает по трём разным причинам, и смешивать их нельзя:
    // тесты отработали и вернули не то; код упал на обращении к базе; код упал сам по себе
    // (например, текст запроса не разобрался). Заголовок «Ответы неверны» годится только
    // для первого случая, иначе он спорит с исходом записи наверху карточки.
    const plat = (M.platform_error_tests || 0) > 0;
    const thrown = !plat && (cat === 'B'
      ? parseBLog(M.log, taskId).items.length > 0 || (M.platform_errors || []).length > 0
      : parseALog(M.errors).items.length > 0);
    const head = plat ? 'Падает при обращении к базе'
      : thrown ? 'Код падает при выполнении' : 'Ответы неверны';
    const metric = tt > 0
      ? (thrown || plat
        ? `0/${tt} тестов пройдено — до сравнения результата дело не дошло`
        : `0/${tt} тестов пройдено — код отработал, но вернул не то`)
      : 'тесты не пройдены';
    add('M', scores.M, head, metric, 'minus');
  }

  // O — оптимальность. Приоритет источника: замер ИСПОЛНЕНИЕМ (есть detail.O.growth —
  // A всегда по числу операций, B — по обращениям к СУБД после нагрузочного прогона) →
  // N/A с причиной (гейт: у нерабочего кода O не меряем) → статический разбор антипаттернов.
  const oG = O.growth, oPo = O.p_opt;
  if (oG != null) {
    const ok = oPo != null ? oG - oPo <= 0.2 : oG <= 0.2;
    if (cat === 'A') {
      add('O', scores.O, ok ? 'Оптимальный класс роста' : 'Класс роста хуже оптимума',
        `число операций растёт как ${growF(oG)}${oPo != null ? ` (оптимум ${growF(oPo)})` : ''}`,
        scores.O >= 8 ? 'full' : 'minus');
    } else { // B — обращения к СУБД на растущей базе
      const cs = O.counts || [], sz = O.sizes || [];
      const nums = (cs.length >= 2 && cs[0] != null && sz.length >= 2)
        ? `обращений к СУБД ${cs[0]}→${cs[cs.length - 1]} при росте базы ×${Math.round(sz[sz.length - 1] / sz[0])} · ` : '';
      add('O', scores.O, ok ? 'Оптимально: берёт данные набором' : 'Запрос в цикле',
        `${nums}растёт как ${growF(oG)}${oPo != null ? ` (оптимум ${growF(oPo)})` : ''}`, ok ? 'full' : 'minus');
    }
  } else if (scores.O == null) {
    add('O', null, cat === 'A' ? 'Не измерено' : 'Оптимальность не оценивается',
      cat === 'B' && st === 'candidate_error' ? 'код не скомпилировался — у нерабочего кода O не меряем'
        : (O.note ? String(O.note).slice(0, 90) : 'код не исполнился на нагрузочном прогоне'), 'na');
  } else { // статический разбор антипаттернов (B без нагрузочного замера)
    const wait = isPerf ? ' · нагрузочный замер не прогнан' : '';
    if (scores.O >= 10) add('O', scores.O, 'Явных антипаттернов нет', 'статический разбор кода чистый' + wait, 'full');
    else {
      const codes = (O.codes || []).map((c) => ANTI[c] || c);
      add('O', scores.O, 'Есть тяжёлый антипаттерн',
        (codes.length ? `статика: ${codes.join(', ')}` : 'статический разбор кода') + wait, 'minus');
    }
  }

  // P — платформа (только B)
  if (cat === 'B') {
    // Сначала «не измерено»: у такой записи балла нет вовсе, и ярлык потери («−10») ей не
    // положен — терять нечего там, где проверки не было. Причину берём из detail.P.unmeasured,
    // её ставит скорер (metrics/smop/atomic/l1/1.4.0.yaml, P.pre_check и P.signal.db_access).
    if (scores.P == null) {
      const why = {
        candidate_error: 'код не запустился — проверять нечего',
        no_entry: 'нужной функции в ответе нет — проверять нечего',
        query_never_parsed: 'текст запроса не разобрался — до имён метаданных дело не дошло',
        no_db_access: 'код ни разу не обратился к данным — по техжурналу обращений нет',
        query_never_parsed_all: 'ни один тест не дошёл до метаданных',
      }[P.unmeasured] || 'проверка обращений к метаданным не состоялась';
      add('P', null, 'Обращения к метаданным не проверялись', why, 'na');
    }
    else if ((scores.P ?? 0) >= 10)
      add('P', scores.P, 'Все обращения к метаданным отработали', '0 платформенных ошибок', 'full');
    else {
      const pe = M.platform_error_tests || 0, mk = (M.platform_errors || [])[0];
      const query = String(M.log || '').split(/;+/).map((p) => queryErrorFrom(p, taskId)).find(Boolean);
      add('P', scores.P, 'Падает на обращении к платформе', query
        ? `${pe} ${plural(pe, 'тест', 'теста', 'тестов')} ${plural(pe, 'падает', 'падают', 'падают')} на запросе · ${query}`
        : `${pe} ${plural(pe, 'тест', 'теста', 'тестов')} с ошибкой поля/объекта${mk ? ` · «${mk}»` : ''}`, 'minus');
    }
  }
  return out;
}

/* Данные нагрузочного замера O для графика: как растёт «стоимость» с размером входа/базы.
   A: число операций (codestat) на растущем входе; B: обращения к СУБД на растущей базе (после прогона).
   Есть только если замер реально исполнялся (detail.O.growth задан) — иначе вкладки нет. */
function perfData(cat, detail) {
  const O = detail.O || {};
  if (O.growth == null) return null;
  const sizes = O.sizes || [];
  const series = O.ops || O.counts || [];
  if (sizes.length < 2 || series.length !== sizes.length) return null;
  return {
    sizes,
    series,
    growth: r2(O.growth),                              // число — для расчёта «близко ли к оптимуму»
    pOpt: O.p_opt == null ? null : r2(O.p_opt),
    growthF: growF(O.growth),                       // формула для подписи (N¹, N¹·⁵)
    pOptF: growF(O.p_opt),
    unit: cat === 'A' ? 'операций' : 'обращений к СУБД',
    xlabel: cat === 'A' ? 'размер входа' : 'размер базы',
  };
}

function genTasks(name) {
  const out = [];
  for (const [cat, exp] of [['A', expA], ['B', expB]]) {
    const list = exp[name] || [];
    const scores = (cat === 'A' ? A : B).perTask[name] || {};
    for (const t of list) {
      const s = scores[t.taskId]?.[t.runIndex] || {};
      const sc = s.scores || {};
      out.push({
        taskId: t.taskId, runIndex: t.runIndex,
        taskName: t.taskName,
        category: cat,
        scores: { S: pick(sc.S), M: pick(sc.M), O: pick(sc.O), P: pick(sc.P), Q: r2(sc.Q) },
        diag: diagnose(cat, s.detail || {}, t.taskId),
        breakdown: breakdown(cat, t.taskId, sc, s.detail || {}),
        errorLines: errLines(cat, s.detail || {}),
        perf: perfData(cat, s.detail || {}),
        meta: t.meta,
        codeHtml: highlight(t.code),
        empty: !t.code,
      });
    }
  }
  return out.sort((x, y) => (x.category === y.category ? taskNum(x.taskId) - taskNum(y.taskId) : x.category < y.category ? -1 : 1));
}

let genCount = 0;
const writtenGen = new Set();
// Второй срез тех же генераций — по ЗАДАЧАМ (для карты банка задач). Собираем в том же
// проходе: genTasks() дорогая (внутри Shiki), второй раз её звать нельзя.
const byTask = new Map(); // taskId → [клетка по модели, в порядке models]
for (const m of models) {
  const tasks = genTasks(m.name);
  if (!tasks.length) continue;
  fs.writeFileSync(path.join(GEN_DIR, `${m.id}.json`), JSON.stringify({ id: m.id, name: m.name, tasks }));
  writtenGen.add(`${m.id}.json`);
  genCount += tasks.length;
  for (const t of tasks) {
    if (!byTask.has(t.taskId)) byTask.set(t.taskId, []);
    byTask.get(t.taskId).push({
      m: m.id,
      Q: t.scores.Q, S: t.scores.S, M: t.scores.M, O: t.scores.O, P: t.scores.P,
      o: t.diag.outcome,
      p: t.diag.tests?.passed ?? null,
      t: t.diag.tests?.total ?? null,
      why: t.diag.errors[0] || null,      // короткая человеческая причина падения
      tok: t.meta.tokens, cost: t.meta.cost, sec: r1(t.meta.time),
    });
  }
}
// подчистить файлы моделей, которых больше нет в прогоне
for (const f of fs.readdirSync(GEN_DIR)) if (f.endsWith('.json') && !writtenGen.has(f)) fs.rmSync(path.join(GEN_DIR, f));

/* ---- 5b. Условие и тесты задач (одинаковы у всех моделей → отдельный tasks.json) ---- */
function loadTaskInfo() {
  const info = {};
  let cases = 0;
  for (const cat of ['a', 'b']) {
    const base = path.join(REPO, 'tasks', 'prism-1', '1.0', `category_${cat}`);
    if (!fs.existsSync(base)) continue;
    for (const dir of fs.readdirSync(base)) {
      const tp = path.join(base, dir, 'task.yaml');
      if (!fs.existsSync(tp)) continue;
      const t = readYAML(tp);
      // База 1С — распарсенная спека (рендерим карточками объектов, не YAML)
      const cfg = path.join(base, dir, 'config_spec.yaml');
      const config = fs.existsSync(cfg) ? readYAML(cfg) : null;
      // Тесты — A: структурированные кейсы (вход→ожидание); B: BSL-проверки (подсветка)
      const bsl = path.join(base, dir, 'tests.bsl');
      const yml = path.join(base, dir, 'tests.yaml');
      let testsHtml = '';
      let tests = null;
      if (fs.existsSync(bsl)) {
        const txt = fs.readFileSync(bsl, 'utf8');
        testsHtml = highlightAs(txt, 'bsl');
        cases += (txt.match(/^\s*(?:Процедура|Функция)\b/gim) || []).length;
      } else if (fs.existsSync(yml)) {
        tests = readYAML(yml).tests || [];
        cases += tests.length;
      }
      info[t.id] = {
        name: t.name || t.id,
        category: cat.toUpperCase(),
        prompt: (t.prompt || '').trim(),
        signature: t.signature || '',
        difficulty: t.difficulty || '',
        entryPoint: t.entry_point || '',
        tags: t.tags || {},
        config,
        tests,
        testsHtml,
      };
    }
  }
  return { info, cases };
}
const taskInfo = loadTaskInfo();
fs.writeFileSync(path.join(WEB, 'public', 'data', 'tasks.json'), JSON.stringify(taskInfo.info));

/* ---- 5c. Мета страницы задач: параметры генерации + системные промпты ---- */
const execution = readYAML(path.join(REPO, 'config', 'execution.yaml'));
const generation = readYAML(path.join(REPO, 'releases', legacy + '.yaml')).generation;
const readProfile = (folder, {profile, version}) => {
  const data = readYAML(path.join(REPO, 'generation', folder, profile, version + '.yaml'));
  if (data.id !== profile || data.version !== version) throw new Error(`Invalid profile ${folder}/${profile}/${version}`);
  return data;
};
const generationParams = readProfile('params', generation.params);
const promptsCfg = readProfile('prompts/code', generation.prompts);
const mp = [generationParams, ...Object.values(generationParams.overrides || {})];
const temps = [...new Set(Object.values(mp).map((m) => m.temperature).filter((v) => v != null))];
const runsSet = [...new Set(Object.values(mp).map((m) => m.runs).filter((v) => v != null))];
const tasksMeta = {
  params: {
    max_tokens: generationParams.max_tokens ?? null,
    concurrency: execution.concurrency.generation,
    temperature: temps.length === 1 ? temps[0] : temps,        // у всех 0.1 → одно число
    runs: runsSet.length === 1 ? runsSet[0] : runsSet,
  },
  prompts: { A: (promptsCfg.system?.A || '').trim(), B: (promptsCfg.system?.B || '').trim() },
  order: Object.entries(taskInfo.info)
    .map(([id, t]) => ({ id, name: t.name, category: t.category, difficulty: t.difficulty }))
    .sort((a, b) => (a.category === b.category ? taskNum(a.id) - taskNum(b.id) : a.category < b.category ? -1 : 1)),
};
fs.writeFileSync(path.join(WEB, 'public', 'data', 'tasks_meta.json'), JSON.stringify(tasksMeta));

/* ---- 5d. Карта банка задач: агрегаты по задаче + матрица «задача × модель» ----
   Строки — задачи, столбцы — модели В ПОРЯДКЕ РАНГА (сильнейшая слева): так на карте
   видна «лестница». Клетки — те же генерации, что в gen/<model>.json, только повёрнутые. */
const ranked = [...models].sort((a, b) => (a.rank ?? Infinity) - (b.rank ?? Infinity));
const matrix = {
  tagLabels, // человеческие подписи тегов задач (те же, что в лидерборде)
  models: ranked.map((m) => ({ id: m.id, name: m.name, family: m.family, vendor: m.vendor, q: m.qOverall, qA: m.qA, qB: m.qB })),
  tasks: tasksMeta.order.map((t) => {
    const info = taskInfo.info[t.id] || {};
    const byModel = Object.fromEntries((byTask.get(t.id) || []).map((r) => [r.m, r]));
    const cells = ranked.map((m) => {
      const r = byModel[m.id];
      if (!r) return null;
      const { m: _id, ...cell } = r;
      return cell;
    });
    const got = cells.filter(Boolean);
    const avg = (k) => {
      const v = got.map((c) => c[k]).filter((x) => x != null);
      return v.length ? r1(v.reduce((a, b) => a + b, 0) / v.length) : null;
    };
    const outcomes = {};
    const causes = {};
    for (const c of got) {
      outcomes[c.o] = (outcomes[c.o] || 0) + 1;
      if (c.o !== 'solved' && c.why) causes[c.why] = (causes[c.why] || 0) + 1;
    }
    return {
      id: t.id, name: t.name, cat: t.category, difficulty: t.difficulty,
      tags: info.tags || {},
      nTests: Array.isArray(info.tests) ? info.tests.length : null,
      hasCfg: !!info.config,
      n: got.length,
      solved: outcomes.solved || 0,
      avg: { S: avg('S'), M: avg('M'), O: avg('O'), P: avg('P'), Q: avg('Q') },
      outcomes,
      causes: Object.entries(causes).sort((a, b) => b[1] - a[1]).slice(0, 3),
      cells,
    };
  }),
};
fs.writeFileSync(path.join(WEB, 'public', 'data', 'task_matrix.json'), JSON.stringify(matrix));

// тест-кейсы и генерации — берём из бейджей README (их считает `prism docs`), чтобы 1:1 с публикацией
const readme = fs.readFileSync(path.join(REPO, 'README.md'), 'utf8');
const badgeNum = (re) => { const m = readme.match(re); return m ? Number(m[1]) : null; };
const nodeGens = Object.values(expA).reduce((s, l) => s + l.length, 0) + Object.values(expB).reduce((s, l) => s + l.length, 0);
const gens = badgeNum(/badge\/генераций[^-]*-(\d+)/) ?? nodeGens;
const cases = badgeNum(/badge\/тест--кейсов-(\d+)/) ?? taskInfo.cases;

/* ---- 5d. Журнал изменений витрины (курируемый, человеческий) ----
   Единственный источник — docs/archive/changelog.md. Питает и ленту «что нового» на лидерборде
   (верхняя запись), и страницу /changelog. Формат записи:
     ## ГГГГ-ММ-ДД · заголовок          (можно «## ГГГГ-ММ-ДД · v1.10.0 · заголовок»)
     <необязательное пояснение в пару строк>
     - пункт
       продолжение пункта — с отступом
     - пункт
     <необязательные абзацы после списка>
   Дату держим ISO (машиночитаемо), для показа переводим в «19 июля» здесь же. */
const GH_REPO = 'genlab-1c/prism';
const MONTHS_RU = ['января', 'февраля', 'марта', 'апреля', 'мая', 'июня',
  'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря'];
const ruDate = (iso) => {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  if (!m) return { short: iso, full: iso };
  const d = Number(m[3]), mon = MONTHS_RU[Number(m[2]) - 1] || '';
  return { short: `${d} ${mon}`, full: `${d} ${mon} ${m[1]}` };
};
function loadChangelog() {
  const p = path.join(REPO, 'docs', 'archive', 'changelog.md');
  if (!fs.existsSync(p)) return [];
  const lines = fs.readFileSync(p, 'utf8').split('\n');
  const entries = [];
  let cur = null;
  for (const raw of lines) {
    const h = raw.match(/^##\s+(\d{4}-\d{2}-\d{2})\s*·\s*(.+?)\s*$/);
    if (h) {
      if (cur) entries.push(cur);
      const { short, full } = ruDate(h[1]);
      // Версия в заголовке записи. Чип версии обычно приходит из git-тега, но пока релиз не
      // оттегирован, тега нет, а сказать «это версия такая-то» уже нужно. Тогда номер пишется
      // прямо в заголовке, а когда тег появится, запись и релиз сойдутся по дате как обычно.
      let title = h[2].trim(), version = null;
      const v = title.match(/^(v\d+\.\d+\.\d+)\s*·\s*(.+)$/);
      if (v) { version = v[1]; title = v[2].trim(); }
      cur = { date: h[1], dateShort: short, dateFull: full, title, version, summary: '', items: [], outro: [] };
      continue;
    }
    if (!cur) continue;            // всё до первой записи (заголовок H1, интро) — пропускаем
    if (/^#{1,2}\s/.test(raw)) { entries.push(cur); cur = null; continue; }
    const b = raw.match(/^\s*[-*]\s+(.+?)\s*$/);
    if (b) { cur.items.push(b[1].trim()); continue; }
    const t = raw.trim();
    if (!t) { cur.gap = true; continue; }   // пустая строка разрывает абзац
    // Не пункт и не заголовок. Различаем по отступу: строка с отступом — перенос последнего
    // пункта, строка с нулевой позиции — самостоятельный абзац. Без этого текст после списка
    // приклеивался к последнему пункту и читался как его продолжение.
    const indented = /^\s/.test(raw);
    if (cur.items.length && indented) { cur.items[cur.items.length - 1] += ' ' + t; cur.gap = false; continue; }
    if (cur.items.length) {
      if (cur.gap || !cur.outro.length) cur.outro.push(t);
      else cur.outro[cur.outro.length - 1] += ' ' + t;
      cur.gap = false;
      continue;
    }
    cur.summary = (cur.summary ? cur.summary + ' ' : '') + t;
    cur.gap = false;
  }
  if (cur) entries.push(cur);
  return entries;
}
const changelog = loadChangelog();
// Модели в записях выделены **жирным**. Имя, совпавшее с моделью лидерборда, превращается
// в ссылку на её карточку: в модалке журнала и в RSS-ленте.
const modelIdByName = new Map(models.map((m) => [m.name, m.id]));
for (const e of changelog) {
  const found = new Map();
  for (const hit of [e.title, e.summary, ...e.items, ...(e.outro || [])].join('\n').matchAll(/\*\*([^*]+)\*\*/g)) {
    if (modelIdByName.has(hit[1])) found.set(hit[1], modelIdByName.get(hit[1]));
  }
  e.models = [...found].map(([name, id]) => ({ name, id }));
}

/* ---- 5e. Релизы бенчмарка (git-теги + заголовки с GitHub) ----
   Второй поток журнала: версии. Даты и номера берём из тегов репозитория (значит CI обязан
   их выкачивать: deploy.yml держит fetch-depth 0). Заголовок релиза живёт только на GitHub,
   поэтому тянем его API на билде и кладём в src/data/releases.json — этот кэш и выручает,
   когда сборка идёт офлайн или упёрлась в лимит API. Запасной вариант — тема тега. */
const RELEASES_CACHE = path.join(WEB, 'src', 'data', 'releases.json');
// Первый абзац текста релиза, без markdown: строка «## [1.9.1] — дата» и списки пропускаются.
const firstParagraph = (body) => {
  const para = String(body || '').replace(/\r/g, '').split(/\n\s*\n/)
    .find((x) => x.trim() && !/^\s*#/.test(x) && !/^\s*[-*]\s/.test(x));
  return para ? para.replace(/\s*\n\s*/g, ' ').replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/`([^`]+)`/g, '$1').replace(/\[([^\]]+)\]\([^)]+\)/g, '$1').trim() : '';
};
const cleanTitle = (t) => String(t || '')
  .replace(/^PRISM\s+v?\d+(?:\.\d+)*\s*[—–-]\s*/i, '')   // «PRISM v1.9.1 — ...» → номер уже есть в чипе
  .replace(/\.$/, '').trim();

async function releaseTitles() {
  try {
    const ctrl = new AbortController();
    const t = setTimeout(() => ctrl.abort(), 4000);
    const r = await fetch(`https://api.github.com/repos/${GH_REPO}/releases?per_page=100`,
      { headers: { 'User-Agent': 'prism-web' }, signal: ctrl.signal });
    clearTimeout(t);
    if (r.ok) {
      const map = {};
      for (const rel of await r.json()) map[rel.tag_name] = { title: cleanTitle(rel.name), summary: firstParagraph(rel.body) };
      fs.writeFileSync(RELEASES_CACHE, JSON.stringify(map, null, 2) + '\n');
      return map;
    }
  } catch { /* сети нет или лимит API — ниже подхватим кэш */ }
  try { return readJSON(RELEASES_CACHE); } catch { return {}; }
}

async function loadReleases() {
  let raw = '';
  try {
    raw = execSync("git tag -l --sort=-creatordate --format='%(refname:short)|%(creatordate:short)|%(contents:subject)'",
      { cwd: REPO, encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] });
  } catch { return []; }                       // не git-чекаут (архив, песочница) — лента просто пустая
  const titles = await releaseTitles();
  const out = [];
  for (const line of raw.split('\n')) {
    const [tag, date, subject] = line.trim().replace(/^'|'$/g, '').split('|');
    if (!/^v\d+\.\d+\.\d+$/.test(tag || '')) continue;   // только релизные теги (paper-baseline и прочие — мимо)
    const { short, full } = ruDate(date);
    out.push({ kind: 'release', date, dateShort: short, dateFull: full, version: tag,
      // кэш старого формата хранил только строку-заголовок
      title: (typeof titles[tag] === 'string' ? titles[tag] : titles[tag]?.title) || cleanTitle(subject),
      summary: typeof titles[tag] === 'object' ? titles[tag].summary || '' : '',
      url: `https://github.com/${GH_REPO}/releases/tag/${tag}` });
  }
  return out;
}
const releases = await loadReleases();

/* ---- 5f. RSS-лента журнала (public/feed.xml) ----
   Те же два потока, что в модалке журнала: записи docs/archive/changelog.md и релизы. У записей
   журнала нет своей страницы на сайте — ссылка ведёт на лидерборд, где изменение видно;
   guid делаем по дате, он стабилен между сборками. Релиз ведёт на свою страницу GitHub.
   SITE обязан совпадать с `site` в astro.config.mjs. */
const SITE = 'https://prism.genlab-1c.ru';
const xmlEscape = (t) => String(t).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const cdata = (html) => `<![CDATA[${String(html).replace(/]]>/g, ']]]]><![CDATA[>')}]]>`;
const modelUrl = (id) => `${SITE}/m/${id}/`;
// **жирное** → <b>, а если это модель из записи — ссылка на её карточку
const richText = (t, links = {}) => xmlEscape(t)
  .replace(/\*\*([^*]+)\*\*/g, (_, name) =>
    links[name] ? `<a href="${links[name]}"><b>${name}</b></a>` : `<b>${name}</b>`)
  // markdown-ссылка [текст](url): в ленте это обычная ссылка. Абсолютный адрес обязателен —
  // читалка открывает запись вне сайта, относительный путь ей не на что разрешить.
  .replace(/\[([^\]]+)\]\(([^)]+)\)/g, (_, label, href) => `<a href="${href}">${label}</a>`);
const rfc822 = (iso) => new Date(`${iso}T12:00:00+03:00`).toUTCString();
function writeFeed() {
  const items = [
    ...changelog.map((e) => {
      const links = Object.fromEntries(e.models.map((m) => [m.name, modelUrl(m.id)]));
      const html = [
        e.summary && `<p>${richText(e.summary, links)}</p>`,
        e.items.length === 1 && !e.summary
          ? `<p>${richText(e.items[0], links)}</p>`
          : e.items.length && `<ul>${e.items.map((it) => `<li>${richText(it, links)}</li>`).join('')}</ul>`,
        ...(e.outro || []).map((t) => `<p>${richText(t, links)}</p>`),
      ].filter(Boolean).join('');
      return {
        date: e.date, title: e.title.replace(/\*\*([^*]+)\*\*/g, '$1'),
        // одна модель в записи — ведём прямо на её карточку, иначе на лидерборд
        link: e.models.length === 1 ? modelUrl(e.models[0].id) : `${SITE}/`,
        guid: `prism-changelog-${e.date}`, permalink: false, html,
      };
    }),
    ...releases.map((r) => ({
      date: r.date, title: `PRISM ${r.version}${r.title ? ` — ${r.title}` : ''}`, link: r.url, guid: r.url, permalink: true,
      html: `${r.summary ? `<p>${xmlEscape(r.summary)}</p>` : ''}<p><a href="${r.url}">Релиз ${r.version} на GitHub</a></p>`,
    })),
  ].sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : 0));
  const body = items.map((it) => `    <item>
      <title>${xmlEscape(it.title)}</title>
      <link>${xmlEscape(it.link)}</link>
      <guid isPermaLink="${it.permalink}">${xmlEscape(it.guid)}</guid>
      <pubDate>${rfc822(it.date)}</pubDate>
      <description>${cdata(it.html)}</description>
    </item>`).join('\n');
  const xml = `<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">
  <channel>
    <title>PRISM: бенчмарк генерации кода 1С</title>
    <link>${SITE}/</link>
    <atom:link href="${SITE}/feed.xml" rel="self" type="application/rss+xml" />
    <description>Журнал изменений PRISM, открытого исполняемого бенчмарка генерации кода 1С:Предприятия. Новые модели в лидерборде, рост банка задач, пересчёты баллов и релизы.</description>
    <language>ru</language>
    <image>
      <url>${SITE}/assets/icon-144.png</url>
      <title>PRISM: бенчмарк генерации кода 1С</title>
      <link>${SITE}/</link>
      <width>144</width>
      <height>144</height>
    </image>
${items.length ? `    <lastBuildDate>${rfc822(items[0].date)}</lastBuildDate>\n` : ''}${body}
  </channel>
</rss>
`;
  fs.writeFileSync(path.join(WEB, 'public', 'feed.xml'), xml);
  return items.length;
}
const feedItems = writeFeed();

/* ---- 6. Мета для шапки/чипов ---- */
const pyproject = fs.readFileSync(path.join(REPO, 'pyproject.toml'), 'utf8');
const version = (pyproject.match(/version\s*=\s*"([^"]+)"/) || [])[1] || '';
const dateOf = (exp) => { const m = (exp || '').match(/_(\d{4})(\d{2})(\d{2})_/); return m ? `${m[1]}-${m[2]}-${m[3]}` : ''; };
// дата прогона = дата ПОСЛЕДНЕЙ генерации (поле timestamp в рулоне, оно обновляется при
// каждом generate/--resume), а не дата из имени файла (первый прогон). Фолбэк — имя файла.
const expTimestamp = (cat) => { try { const f = expFile(cat); return f ? (readJSON(path.join(RESULTS, f)).timestamp || '') : ''; } catch { return ''; } };
const lastRunIso = [expTimestamp('A'), expTimestamp('B')].filter(Boolean).sort().pop() || '';
const lastRun = /^\d{4}-\d{2}-\d{2}/.test(lastRunIso) ? lastRunIso.slice(0, 10) : dateOf(B.exp);
const tasksA = Math.max(0, ...Object.values(A.summary).map((m) => m.taskCount));
const tasksB = Math.max(0, ...Object.values(B.summary).map((m) => m.taskCount));

/* ---- 6b. Сохраняем последнее подтверждённое число звёзд для офлайн-сборок. */
const starsPath = path.join(WEB, 'src', 'data', 'github.json');
const cachedRepo = readJSON(starsPath);
let repoStars = cachedRepo.repo === GH_REPO ? cachedRepo.stars : null;
try {
  const r = await fetch(`https://api.github.com/repos/${GH_REPO}`, {
    headers: { 'User-Agent': 'prism-web' }, signal: AbortSignal.timeout(4000),
  });
  const count = r.ok ? (await r.json()).stargazers_count : null;
  if (Number.isSafeInteger(count) && count >= 0 && count !== repoStars) {
    repoStars = count;
    fs.writeFileSync(starsPath, JSON.stringify({ repo: GH_REPO, stars: count }, null, 2) + '\n');
  }
} catch { /* Сеть недоступна — оставляем сохранённое значение. */ }

const publication = path.join(RESULTS, 'public', manifest.id + '.json');
const official = officialRows(manifest, ['open','fixed'].includes(manifest.status) && fs.existsSync(publication)
  ? readJSON(publication) : null);
const summary11 = summaryRows(manifest, official, readJSON(path.join(WEB, 'src/data/collecting.json')),
  registries.models, vendorName);
const bankReleases = [readYAML(path.join(REPO, 'releases', legacy + '.yaml')), manifest]
  .map(({ id, version, month, status, tasks, holdout, open_target }) => ({
    id, version: String(version), month, status, open: tasks.length, closed: holdout?.count ?? 0,
    openTarget: open_target ?? tasks.length, closedTarget: holdout?.target ?? 0, current: defaults.default_release === id,
  }));

/* ---- 6c. Банк задач PRISM-1.1: все условия из манифеста выпуска.
   Результаты добавляются только для задач, которые действительно оценены. */
const tasks11 = {};
for (const dir of manifest.tasks) {
  const base = path.join(REPO, dir);
  const t = readYAML(path.join(base, 'task.yaml'));
  const cfg = path.join(base, 'config_spec.yaml');
  const tests = path.join(base, 'tests.bsl');
  const testsYaml = path.join(base, 'tests.yaml');
  const testCount = fs.existsSync(tests)
    ? countBslTests(fs.readFileSync(tests, 'utf8'))
    : readYAML(testsYaml).tests.length;
  tasks11[t.id] = {
    authors: (t.authors || []).map(({ name, github }) => ({ name, github })),
    name: t.name || t.id, category: t.category || 'B', prompt: (t.prompt || '').trim(),
    signature: t.signature || '', difficulty: t.difficulty || '', tags: t.tags || {},
    config: fs.existsSync(cfg) ? readYAML(cfg) : null, testsCount: testCount,
  };
}
// Для публичной сборки достаточно сводного числа из манифеста.
let closedCases = manifest.holdout.test_cases;
if (process.env.PRISM_HOLDOUT_ROOT) {
  const root = process.env.PRISM_HOLDOUT_ROOT;
  const closed = readYAML(path.join(root, 'releases', manifest.id + '.yaml'));
  if (closed.id !== manifest.id || closed.tasks.length !== manifest.holdout.count)
    throw Error('Закрытая часть не соответствует выпуску');
  closedCases = closed.tasks.reduce((n, dir) =>
    n + countBslTests(fs.readFileSync(path.join(root, dir, 'tests.bsl'), 'utf8')), 0);
  if (closedCases !== manifest.holdout.test_cases)
    console.warn(`Обновите holdout.test_cases в манифесте выпуска до ${closedCases}`);
}
if (!Number.isInteger(closedCases) || closedCases < 0)
  throw Error('Для подсчёта тест-кейсов укажите holdout.test_cases в паспорте выпуска');
const cases11 = Object.values(tasks11).reduce((n, task) => n + task.testsCount, closedCases);
fs.writeFileSync(path.join(WEB, 'public', 'data', 'tasks_11.json'), JSON.stringify(tasks11));
const OUT = path.join(WEB, 'src', 'data', 'leaderboard.json');
fs.mkdirSync(path.dirname(OUT), { recursive: true });
fs.writeFileSync(OUT, JSON.stringify({
  meta: { usage: tables.usage, summary11, bankReleases, version, models: models.length, tasksA, tasksB, gens, cases, cases11, lastRun, profileCols, tagLabels, changelog, releases, repo: { url: `https://github.com/${GH_REPO}`, stars: repoStars } },
  models,
}, null, 2) + '\n');

console.log(`✓ leaderboard.json — ${models.length} моделей · A ${tasksA} / B ${tasksB} задач · v${version} · журнал ${changelog.length} записей + ${releases.length} релизов · feed.xml ${feedItems}`);
console.log(`✓ public/data/gen — ${models.length} файлов, ${genCount} генераций с подсветкой BSL`);
{
  const s = matrix.tasks.map((t) => (t.n ? t.solved / t.n : 0));
  const worst = matrix.tasks[s.indexOf(Math.min(...s))];
  console.log(`✓ public/data/task_matrix.json — ${matrix.tasks.length} задач × ${matrix.models.length} моделей · труднее всех ${worst.id} (${Math.round(Math.min(...s) * 100)}%)`);
}
