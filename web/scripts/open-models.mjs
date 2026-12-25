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

export function modelFiles({bank,models,results} = bank11()) {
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
    const runs = task.runs.map(({detail,...stats}) => {
      // Для обзора достаточно первой диагностики открытого решения.
      const {tests,errors,syntax,meta,outcome}=detail;
      const message=tests?.compile_errors?.[0] ?? syntax?.errors?.[0] ?? errors?.[0]?.message;
      return {...stats,outcome,
        ...(typeof message==='string' && {issue:message.slice(0,240)}),
        ...(outcome==='token_limit' && {reasoning:meta?.tokens_reasoning}),
        ...(tests?.meaning_total>0 && {checks:[tests.meaning_passed,tests.meaning_total]}),
      };
    });
    const [a,b] = runs.map(r => r.scores.Q);
    const spread = a == null || b == null ? null : Math.abs(a-b);
    files.push({entry:'runs/'+slug+'/'+id, data:task.runs.map(r => r.detail)});
    return {id,name:catalog[id].name,skill:catalog[id].tags?.skill ?? [],platform:catalog[id].tags?.platform ?? [],open:true,runs,stats:{spread,Q:((a??0)+(b??0))/2}};
  });
  return [{entry:'models/'+slug,data:index},...files];
}

// В карту передаём только итог открытой попытки. Код и трассы загрузит инспектор.
export function openMatrix() {
  const source=bank11();
  const models=source.models.filter(m=>m.slug);
  const files=new Map(modelFiles(source).filter(f=>f.entry.startsWith('models/')).map(f=>[f.entry,f.data]));
  const indexes=models.map(m=>files.get('models/'+m.slug));
  return attemptMatrix(models,indexes);
}

export function attemptMatrix(models,indexes) {
  const columns=models.flatMap(m=>[1,2].map(run=>({
    id:m.id+':'+run, model:m.id, name:m.name, run,
  })));
  const tasks=(indexes[0] ?? []).map(({id,name},i)=>{
    const cells=indexes.flatMap(index=>index[i].runs.map(r=>({
      Q:r.scores.Q,o:r.outcome,p:r.checks?.[0],t:r.checks?.[1],
    })));
    const outcomes={};
    for (const cell of cells) outcomes[cell.o]=(outcomes[cell.o] ?? 0)+1;
    return {id,name,cells,outcomes,n:cells.length,solved:outcomes.solved ?? 0,
      avg:{Q:(indexes.reduce((sum,index)=>sum+index[i].stats.Q,0)/indexes.length).toFixed(2)}};
  });
  return {models:columns,tasks,separateRuns:true};
}
