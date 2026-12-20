/* PRISM web — авто-нарратив по модели из данных лидерборда.
   Никакого ручного текста: ранги, соседи, множители цены и слабые места
   вычисляются из массива моделей. Один источник правды — leaderboard.json. */

const AXIS_LABEL = { S: 'синтаксис', M: 'логика', O: 'оптимизация', P: 'платформа 1С' };

const rankBy = (models, key) => {
  const ranked = models.filter((m) => m[key] != null).sort((a, b) => b[key] - a[key]);
  const rank = {};
  ranked.forEach((m, i) => { rank[m.id] = i + 1; });
  return { rank, total: ranked.length, ordered: ranked };
};

// самая слабая ось категории (с её баллом) — «не для алгоритмики», «проседает логика»
function weakestAxis(scores, order) {
  if (!scores) return null;
  let lo = null;
  for (const ax of order) {
    const v = scores[ax];
    if (v == null) continue;
    if (!lo || v < lo.value) lo = { axis: ax, value: v, label: AXIS_LABEL[ax] };
  }
  return lo;
}

// худший навык/конструкция по профилю (M для A, P для B) — конкретика «слаба на строках»
function weakestTag(catData, labels) {
  const prof = catData?.profile;
  if (!prof) return null;
  let lo = null;
  for (const [tag, cell] of Object.entries(prof)) {
    const v = cell?.value;
    if (v == null) continue;
    if (!lo || v < lo.value) lo = { tag, value: v, label: (labels && labels[tag]) || tag };
  }
  return lo;
}

// курс для отображения: цены в данных в USD, на сайте показываем рубли (как в pricing.yaml ~85)
import currency from '../../../generation/currency.json' with { type: 'json' };
export const RUB_PER_USD = currency.rub_per_usd;
export const formatCost = usd => Number.isFinite(usd) ? (usd * RUB_PER_USD).toFixed(4) + ' ₽' : '—';
const fmtMult = (x) => (x >= 10 ? `${Math.round(x)}×` : `${x.toFixed(1).replace(/\.0$/, '')}×`);
export const fmtRub = (usd) => {
  if (usd == null) return '—';
  const r = usd * RUB_PER_USD;
  return r < 1 ? `${r.toFixed(1)} ₽` : r < 100 ? `${Math.round(r)} ₽` : `${Math.round(r)} ₽`;
};
// цена одной генерации мелкая — показываем с копейками, иначе всё схлопывается в «0 ₽»
export const fmtRubFine = (usd) => {
  if (usd == null) return '—';
  const r = usd * RUB_PER_USD;
  if (r >= 10) return `${Math.round(r)} ₽`;
  if (r >= 1) return `${r.toFixed(1)} ₽`;
  if (r >= 0.01) return `${r.toFixed(2)} ₽`;
  return '<0.01 ₽';
};

/* Главная: структурные факты о модели относительно остальных. */
export function buildInsights(model, models, tagLabels = {}) {
  const overall = rankBy(models, 'qOverall');
  const a = rankBy(models, 'qA');
  const b = rankBy(models, 'qB');

  const rO = overall.rank[model.id];
  const total = overall.total;

  // кому уступает (выше в общем зачёте) / кого обходит (ниже) — ближайшие по рейтингу
  const idx = overall.ordered.findIndex((m) => m.id === model.id);
  const above = overall.ordered.slice(0, idx);
  const below = overall.ordered.slice(idx + 1);
  const losesTo = above.slice(-3).reverse().map((m) => m.name); // ближайшие сверху
  const beats = below.slice(0, 3).map((m) => m.name);            // ближайшие снизу (самые статусные)

  // сильная категория — где выше Q (для 1С обычно профильная B); показываем всегда
  const strongCat = (model.qB != null && model.qA != null)
    ? (model.qB >= model.qA ? 'B' : 'A')
    : (model.qB != null ? 'B' : model.qA != null ? 'A' : null);
  const strongQ = strongCat === 'B' ? model.qB : model.qA;
  const strongS = strongCat === 'B' ? model.B?.S : model.A?.S;

  // слабость — самая низкая ОСЬ по обеим категориям; озвучиваем, только если реально низкая
  const WEAK_THRESHOLD = 7;
  const cands = [
    ...(model.A ? [{ ...weakestAxis(model.A, ['S', 'M', 'O']), cat: 'A' }] : []),
    ...(model.B ? [{ ...weakestAxis(model.B, ['S', 'M', 'O', 'P']), cat: 'B' }] : []),
  ].filter((x) => x && x.value != null);
  cands.sort((x, y) => x.value - y.value);
  const weakSpot = cands[0] && cands[0].value < WEAK_THRESHOLD ? cands[0] : null;
  const weakCat = weakSpot?.cat || null;
  const weakTag = weakCat === 'A'
    ? weakestTag(model.A, tagLabels)
    : weakCat === 'B' ? weakestTag(model.B, tagLabels) : null;

  // экономика: дешевле ли всех, кто выше; множители против названных конкурентов
  const myCost = model.econ?.genCost ?? null;
  const named = [...losesTo, ...beats];
  const cheaperThan = [];
  const pricierThan = []; // симметрия «дешевле»: против кого эта модель заметно дороже (та же граница 1.3×)
  if (myCost != null && myCost > 0) {
    for (const nm of named) {
      const other = models.find((m) => m.name === nm);
      const oc = other?.econ?.genCost;
      if (oc == null) continue;
      if (oc / myCost >= 1.3) cheaperThan.push({ name: nm, mult: fmtMult(oc / myCost) });
      else if (oc > 0 && myCost / oc >= 1.3) pricierThan.push({ name: nm, mult: fmtMult(myCost / oc) });
    }
  }
  const aboveCosts = above.map((m) => m.econ?.genCost).filter((c) => c != null);
  const cheaperThanAllAbove = myCost != null && aboveCosts.length > 0 && aboveCosts.every((c) => c > myCost);
  // кто дешевле, но слабее (как DeepSeek) — честная оговорка
  const cheaperButWeaker = below
    .filter((m) => m.econ?.genCost != null && myCost != null && m.econ.genCost < myCost)
    .map((m) => m.name);

  // скорость и токены относительно группы
  const times = models.map((m) => m.econ?.avgTime).filter((t) => t != null);
  const slowest = model.econ?.avgTime != null && times.length > 0 && model.econ.avgTime >= Math.max(...times);
  const outs = models.map((m) => m.econ?.tokensOut).filter((t) => t != null).sort((x, y) => x - y);
  const median = outs.length ? outs[Math.floor(outs.length / 2)] : null;
  const economical = model.econ?.tokensOut != null && median != null && model.econ.tokensOut <= median;

  return {
    name: model.name,
    family: model.family,
    rankOverall: rO, total,
    qOverall: model.qOverall,
    rankA: a.rank[model.id], totalA: a.total, qA: model.qA,
    rankB: b.rank[model.id], totalB: b.total, qB: model.qB,
    losesTo, beats,
    strongCat, strongQ, strongS, weakCat, weakSpot, weakTag,
    genCost: myCost, genCostFmt: fmtRubFine(myCost),
    cheaperThan, pricierThan, cheaperThanAllAbove, cheaperButWeaker,
    tokensOut: model.econ?.tokensOut ?? null, economical,
    avgTime: model.econ?.avgTime ?? null, slowest,
    bScores: model.B, aScores: model.A,
  };
}

/* Однострочная сводка для OG-описания и мета-тегов. */
export function shortSummary(ins) {
  const parts = [];
  parts.push(ins.rankOverall <= 3 ? `ТОП-${ins.rankOverall} общего зачёта` : `${ins.rankOverall}-е из ${ins.total} в общем зачёте`);
  if (ins.strongCat) parts.push(`силён на категории ${ins.strongCat} (Q ${ins.strongQ?.toFixed(2)})`);
  if (ins.genCost != null) parts.push(`${ins.genCostFmt} за генерацию`);
  return parts.join(' · ');
}
