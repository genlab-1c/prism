import fs from 'node:fs';
import path from 'node:path';
import { isDeepStrictEqual } from 'node:util';

const VENDOR = {
  anthropic: 'Anthropic', openai: 'OpenAI', google: 'Google', deepseek: 'DeepSeek',
  alibaba: 'Alibaba', zhipu: 'Zhipu', yandex: 'Yandex', sber: 'Sber',
  xai: 'xAI', xiaomi: 'Xiaomi', minimax: 'MiniMax', moonshot: 'Moonshot', meta: 'Meta', mistral: 'Mistral',
};
// незнакомый вендор — хотя бы с заглавной, а не сырой id вроде «xai»
export const vendorName = (v) => VENDOR[v] || (v ? v[0].toUpperCase() + v.slice(1) : '');

export function readSummary(results, bank, catalog, detailed = false) {
  const relative = bank.status === 'collecting'
    ? ['collecting', bank.id, bank.tasks.length + '-' + bank.holdout.count + '.json']
    : ['public', bank.id + '.json'];
  const file = path.join(results, ...relative);
  if (!fs.existsSync(file)) return [];
  return summaryRows(bank, JSON.parse(fs.readFileSync(file, 'utf8')), catalog, detailed);
}

// Обе сводки упорядочены харнессом по точному Q до округления.
export function summaryRows(bank, publication, catalog, detailed = false) {
  if (!publication || !['collecting', 'open', 'fixed'].includes(bank.status)) return [];
  const open = bank.tasks.length;
  const closed = bank.holdout.count;
  const collecting = bank.status === 'collecting';
  const matches = collecting
    ? publication.collecting?.open === open && publication.collecting?.closed === closed
    : !publication.collecting && bank.integrity?.holdout_digest &&
      isDeepStrictEqual(publication.integrity, bank.integrity) &&
      open === bank.open_target && closed === bank.holdout.target;
  if (!matches || publication.release !== bank.id || !publication.models?.length)
    throw Error('Публикация не соответствует паспорту банка');
  const channels = {openrouter:'OpenRouter', coreweave:'CoreWeave', aitunnel:'AI Tunnel', deepinfra:'DeepInfra'};
  const seen = new Set();
  return publication.models.map((row, i) => {
    const {model_key:id, provider, inference, all, preview = {}} = row;
    const model = catalog[id];
    if (!model || ![id, provider, inference].every(v => typeof v === 'string' && v.trim()) ||
        seen.has(id) || row.open.tasks !== open || row.holdout.tasks !== closed ||
        all.tasks !== open + closed || all.attempts !== 2 * all.tasks ||
        row.open.attempts !== 2 * open || row.holdout.attempts !== 2 * closed)
      throw Error('Повтор модели, неполное покрытие или неизвестный маршрут');
    if (row.open_details && !/^[a-f0-9]{64}$/.test(row.open_details))
      throw Error('Неверная ссылка на открытые задачи');
    seen.add(id);
    const scores = [...'QSMOP'].map(axis => {
      const value = all.scores[axis];
      if (value === null && axis !== 'Q') return null;
      if (!Number.isFinite(value) || value < 0 || value > 10) throw Error('Некорректный балл');
      return value;
    });
    const { attempts, solved, accepted, coverage } = all;
    if (![solved, accepted].every(n => Number.isInteger(n) && n >= 0 && n <= attempts) ||
        !(coverage === null || (Number.isFinite(coverage) && coverage >= 0 && coverage <= 1)))
      throw Error('Некорректная сводка испытаний');
    const [qOverall,S,M,O,P] = scores;
    const {axes_done:axesDone, axes_total:axesTotal} = all;
    if (accepted > solved || !Number.isInteger(axesDone) || !Number.isInteger(axesTotal) ||
        axesDone < 0 || axesDone > axesTotal)
      throw Error('Некорректная сводка испытаний PRISM-1.1');
    const {search_tokens:search, code_tokens:code, successes} = preview;
    const tokens = Number.isSafeInteger(search) && Number.isSafeInteger(code) ? search + code : null;
    if ((tokens != null && (search < 0 || code < 0)) ||
        (successes && (successes.length !== 3 || successes.reduce((a,b)=>a+b,0) !== attempts/2 ||
          successes[0]*2 + successes[1] !== solved)) ||
        (preview.pairs != null && (preview.pairs > attempts/2 || !!preview.pairs !== (preview.spread != null))))
      throw Error('Сводка превью не соответствует результатам модели');
    const stats = row.analytics;
    if (stats && (Object.values(stats.outcomes).reduce((a,b)=>a+b,0) !== attempts ||
        Object.values(stats.search.stops).reduce((a,b)=>a+b,0) !== attempts ||
        (stats.outcomes.solved || 0) !== solved))
      throw Error('Аналитика не соответствует итогам испытаний');
    const levels = Object.keys(row.reasoning_efforts || {});
    const quant = Object.keys(row.quantization_by_request || {});
    return {
      ...(detailed ? {rankedCount:publication.models.length} : {}),
      ...(detailed && stats ? {report:{
        ...stats, open:row.open, holdout:row.holdout, all, status:row.inference_status,
        protocol:publication.protocol_version, constitution:publication.constitution_version,
        release:publication.release, profile:publication.smop_profile,
      }} : {}),
      ...(stats && !detailed ? {metrics:{
        status:row.inference_status, seconds:stats.median_seconds, limits:stats.outcomes.token_limit ?? 0,
      }} : {}),
      id, slug:row.open_details, rank:i+1, name:model.name, vendor:model.vendor, family:vendorName(model.vendor),
      weights:model.weights, released:model.released,
      provider:channels[row.provider] || row.provider, inference:channels[row.inference] || row.inference,
      effort:(levels.length > 1 ? 'разные' : levels[0] === 'unknown' ? null : levels[0]),
      quantization:quant.map(q => q === 'unknown' ? 'нет данных' : q.toUpperCase()).join(', '),
      requestedQuantization:row.requested_quantization,
      advertisedQuantization:row.advertised_quantization, catalogDate:row.catalog_date,
      qOverall,S,M,O,P, attempts, passed:solved, acceptedCount:accepted,
      solved:solved/attempts, accepted:accepted/attempts, axesDone, axesTotal,
      coverage:axesTotal ? axesDone/axesTotal : null, spread:preview.spread, pairs:preview.pairs,
      tokens,
      preview: {
        date:preview.date, temperature:preview.temperature, max_tokens:preview.max_tokens,
        search_tokens:search, code_tokens:code, successes,
      },
    };
  });
}
