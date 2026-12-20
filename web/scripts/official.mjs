import { isDeepStrictEqual } from 'node:util';

export function officialRows(bank, publication) {
  if (!['open', 'fixed'].includes(bank.status) || !publication) return [];
  const open = bank.tasks.length;
  const closed = bank.holdout.count;
  if (!bank.integrity?.holdout_digest || publication.release !== bank.id ||
      !isDeepStrictEqual(publication.integrity, bank.integrity) ||
      open !== bank.open_target || closed !== bank.holdout.target ||
      !publication.models?.length) throw Error('Публикация не соответствует паспорту банка');
  const seen = new Set();
  return publication.models.map(row => {
    const { model_key, provider, inference, all } = row;
    if (![model_key, provider, inference].every(v => typeof v === 'string' && v.trim()) ||
        seen.has(model_key) || row.open.tasks !== open || row.holdout.tasks !== closed ||
        all.tasks !== open + closed || all.attempts !== 2 * all.tasks ||
        row.open.attempts !== 2 * open || row.holdout.attempts !== 2 * closed)
      throw Error('Повтор модели, неполное покрытие или неизвестный маршрут');
    seen.add(model_key);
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
    const price = Number.isFinite(all.cost_usd) ? all.cost_usd / attempts : null;
    return { model_key, provider, inference, scores, attempts, solved, accepted, coverage,
      price, preview:row.preview, reasoning_efforts:row.reasoning_efforts,
      requested_quantization:row.requested_quantization, quantization_by_request:row.quantization_by_request,
      axesDone: all.axes_done, axesTotal: all.axes_total };
  });
}

// Обе стадии выпуска используют один формат строки и каталог generation/models.yaml.
export function summaryRows(bank, official, snapshot, catalog, vendorName) {
  const collecting = bank.status === 'collecting' && bank.id === snapshot.release &&
    bank.tasks.length === snapshot.open && bank.holdout.count === snapshot.closed;
  // Реестр уже упорядочен по точному Q харнесса. В активном банке сортируем
  // копию по сохранённому Q до округления для экрана, сохраняя порядок при равенстве.
  const source = collecting
    ? [...snapshot.models].sort((a,b) => b.scores.Q - a.scores.Q)
    : official;
  const channels = {openrouter:'OpenRouter', coreweave:'CoreWeave', aitunnel:'AI Tunnel'};
  const seen = new Set();
  return source.map((row, i) => {
    const {model_key:id, attempts, solved, accepted, preview = {}} = row;
    const model = catalog[id];
    if (!model || seen.has(id) || attempts !== 2 * (bank.tasks.length + bank.holdout.count))
      throw Error('Неизвестная модель, повтор или неполный прогон PRISM-1.1');
    seen.add(id);
    const [qOverall,S,M,O,P] = collecting ? [...'QSMOP'].map(k => row.scores[k]) : row.scores;
    const axesDone = row.axesDone ?? row.axes_done;
    const axesTotal = row.axesTotal ?? row.axes_total;
    if (!Number.isFinite(qOverall) || qOverall < 0 || qOverall > 10 ||
        ![solved, accepted].every(n => Number.isInteger(n) && n >= 0 && n <= attempts) ||
        accepted > solved || !Number.isInteger(axesDone) || !Number.isInteger(axesTotal) ||
        axesDone < 0 || axesDone > axesTotal)
      throw Error('Некорректная сводка испытаний PRISM-1.1');
    const {search_tokens:search, code_tokens:code, successes} = preview;
    const tokens = Number.isSafeInteger(search) && Number.isSafeInteger(code) ? search + code : null;
    if ((tokens != null && row.tokens != null && tokens !== row.tokens) ||
        (successes && (successes.length !== 3 || successes.reduce((a,b)=>a+b,0) !== attempts/2 ||
          successes[0]*2 + successes[1] !== solved)) ||
        (preview.pairs != null && (preview.pairs > attempts/2 || !!preview.pairs !== (preview.spread != null))))
      throw Error('Сводка превью не соответствует результатам модели');
    const levels = Object.keys(row.reasoning_efforts || {});
    const quant = Object.keys(row.quantization_by_request || {});
    return {
      id, rank:i+1, name:model.name, vendor:model.vendor, family:vendorName(model.vendor),
      weights:model.weights, released:model.released,
      provider:channels[row.provider] || row.provider, inference:channels[row.inference] || row.inference,
      effort:row.reasoning ?? (levels.length > 1 ? 'разные' : levels[0] === 'unknown' ? null : levels[0]),
      quantization:quant.map(q => q === 'unknown' ? 'нет данных' : q.toUpperCase()).join(', '),
      requestedQuantization:row.requested_quantization,
      qOverall,S,M,O,P, attempts, passed:solved, acceptedCount:accepted,
      solved:solved/attempts, accepted:accepted/attempts, axesDone, axesTotal,
      coverage:axesTotal ? axesDone/axesTotal : null, spread:preview.spread, pairs:preview.pairs,
      tokens:tokens ?? row.tokens,
      preview: {
        date:preview.date, temperature:preview.temperature, max_tokens:preview.max_tokens,
        search_tokens:search, code_tokens:code, successes,
      },
    };
  });
}
