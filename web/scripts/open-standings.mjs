import fs from 'node:fs';
import path from 'node:path';
import yaml from 'js-yaml';
import { vendorName } from './official.mjs';

// Открытый срез не меняет места и исходные данные полной сводки.
export function openStandings({bank, models, results}, community, section = "open") {
  const closed = section === 'holdout';
  if (!closed && section !== 'open') throw Error('Неизвестная выборка');
  if (!models.length || (closed && !bank.holdout.count)) return [];
  const read = file => fs.readFileSync(path.join(results, file), 'utf8');
  const catalog = closed ? null : yaml.load(read('../generation/models.yaml')).models;
  const count = closed ? bank.holdout.count : bank.tasks.length;
  const ids = closed ? [] : bank.tasks.map(folder => yaml.load(read('../' + folder + '/task.yaml')).id).sort();
  const matches = tasks => tasks.length === ids.length && tasks.every((id,i) => id === ids[i]);
  const file = bank.status === 'collecting'
    ? 'collecting/' + bank.id + '/' + bank.tasks.length + '-' + bank.holdout.count + '.json'
    : 'public/' + bank.id + '.json';
  const publication = JSON.parse(read(file));
  const byModel = new Map(publication.models.map(m => [m.model_key, m[section]]));
  const rows = models.map(m => {
    const stats = byModel.get(m.id);
    const model = {...m, tokens:null, metrics:undefined, preview:{
      date:m.preview.date, temperature:m.preview.temperature, max_tokens:m.preview.max_tokens,
    }};
    // В закрытой сводке нет отдельных попыток и разброса по парам.
    if (closed) return project({...model, slug:null}, stats, null, null);
    const tasks = JSON.parse(read('details/' + bank.id + '/' + m.slug + '.json'));
    if (!matches(tasks.map(t => t.id).sort()) || tasks.some(t => t.runs.length !== 2))
      throw Error('Несовпадение состава открытых задач ' + m.id);
    const gaps = tasks.map(t => t.runs.map(r => r.scores.Q))
      .filter(pair => pair.every(Number.isFinite)).map(([a,b]) => Math.abs(a-b));
    return project(model, stats, gaps.length ? gaps.reduce((a,b) => a+b,0)/gaps.length : null, gaps.length);
  });
  for (const entry of closed ? [] : community) {
    if (entry.release !== bank.id || !matches(entry.tasks) || byModel.has(entry.model)) continue;
    if (rows.some(m => m.id === entry.model)) throw Error('Повтор результата Community');
    const model = catalog[entry.model];
    rows.push(project({
      id:entry.model, name:model.name.replace(/ \(public API\)$/i, ''), vendor:model.vendor, family:model.vendor === '1c' ? '1С' : vendorName(model.vendor),
      released:model.released, weights:model.weights, provider:entry.provider, inference:entry.provider,
      communitySource:entry.source, preview:{date:entry.date}, tokens:null,
    }, entry, entry.spread, entry.pairs));
  }
  return rows.sort((a,b) => b.qOverall-a.qOverall || a.id.localeCompare(b.id))
    .map((row,i) => ({...row, rank:i+1}));

  function project(model, stats, spread, pairs) {
    const {attempts,solved,accepted,axes_done:axesDone,axes_total:axesTotal,scores} = stats;
    if (![attempts,solved,accepted,axesDone,axesTotal].every(n => Number.isInteger(n) && n >= 0) ||
        attempts !== count*2 || !Number.isFinite(scores.Q) || !axesTotal || accepted > solved ||
        !['Q','S','M','O','P'].every(k => scores[k] === null ||
          (Number.isFinite(scores[k]) && scores[k] >= 0 && scores[k] <= 10)) ||
        solved > attempts || axesDone > axesTotal) throw Error('Ошибка сводки ' + model.id);
    const {S,M,O,P,Q:qOverall} = scores;
    return {...model,S,M,O,P,qOverall,attempts,passed:solved,acceptedCount:accepted,
      solved:solved/attempts,accepted:accepted/attempts,axesDone,axesTotal,
      coverage:axesDone/axesTotal,spread,pairs};
  }
}
