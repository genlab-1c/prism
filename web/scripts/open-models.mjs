import fs from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';
import yaml from 'js-yaml';
import { readSummary } from './official.mjs';

// Только на сервере Astro или при статической сборке. Закрытое хранилище не нужно.
export function bank11(root = path.resolve('..'), detailed = false) {
  const read = file => yaml.load(fs.readFileSync(path.join(root,file),'utf8'));
  const bank = read('releases/prism-1.1-1226.yaml');
  const results = path.join(root,'results');
  const models = readSummary(results, bank, read('generation/models.yaml').models, detailed);
  return {bank, models, results};
}

export function modelFiles() {
  const {bank,models,results} = bank11();
  const catalog = JSON.parse(fs.readFileSync('public/data/tasks_11.json','utf8'));
  const ids = bank.tasks.map(folder => yaml.load(fs.readFileSync(path.resolve('..',folder,'task.yaml'),'utf8')).id);
  return models.filter(m => m.slug).flatMap(model => {
    const bytes = fs.readFileSync(path.join(results,'details',bank.id,model.slug+'.json'));
    if (createHash('sha256').update(bytes).digest('hex') !== model.slug)
      throw Error('Повреждены материалы открытых задач');
    return projectModel(model.slug, JSON.parse(bytes), ids, catalog);
  });
}

export function projectModel(slug, tasks, ids, catalog) {
  const byId = new Map(tasks.map(t => [t.id,t]));
  if (tasks.length !== ids.length || byId.size !== ids.length)
    throw Error('Неполный набор открытых задач');
  const files = [];
  const index = ids.map(id => {
    const task = byId.get(id);
    if (!catalog[id] || !task || task.runs.length !== 2 ||
        task.runs.some((r,i) => r.index !== i || !r.detail))
      throw Error('Проверьте состав открытых задач и порядок попыток');
    const runs = task.runs.map(({detail,...stats}) => ({...stats,outcome:detail.outcome}));
    const [a,b] = runs.map(r => r.scores.Q);
    const spread = a == null || b == null ? null : Math.abs(a-b);
    files.push({entry:'runs/'+slug+'/'+id, data:task.runs.map(r => r.detail)});
    return {id,name:catalog[id].name,platform:catalog[id].tags?.platform ?? [],open:true,runs,stats:{spread,Q:((a??0)+(b??0))/2}};
  });
  return [{entry:'models/'+slug,data:index},...files];
}
