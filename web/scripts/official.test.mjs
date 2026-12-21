import { fieldsFor } from "../src/lib/slices11.js";
import test from 'node:test';
import assert from 'node:assert/strict';
import { summaryRows } from './official.mjs';
import { projectModel, attemptMatrix } from "./open-models.mjs";

const bank = {id:'bank', status:'collecting', tasks:['open'], holdout:{count:1,target:1}, open_target:1};
const catalog = {test:{name:'Model', vendor:'vendor', released:'2026-01-02', weights:'open'}};
const part = {tasks:1,attempts:2};
const row = {
  model_key:'test', provider:'openrouter', inference:'coreweave', reasoning_efforts:{medium:4},
  open:part, holdout:part, all:{
    tasks:2, scores:{Q:4,S:9,M:4,O:null,P:1}, attempts:4, solved:1, accepted:0,
    axes_done:8, axes_total:14, coverage:8/14,
  },
  preview:{search_tokens:22, code_tokens:13, pairs:1, spread:0, successes:[0,1,1]},
};
const snapshot = {release:'bank', collecting:{open:1,closed:1}, models:[row]};
const project = s => summaryRows(bank, s, catalog);

test('Активный банк использует каталог и проверяет обе части сводки', () => {
  const [m] = project(snapshot);
  assert.equal(m.name, 'Model');
  assert.equal(m.inference, 'CoreWeave');
  assert.equal(m.effort, 'medium');
  assert.equal(m.tokens, 35);
  assert.equal(m.spread, 0);
  assert.equal(m.coverage, 8/14);
  assert.equal(m.O, null);
  assert.throws(() => project({...snapshot, collecting:{open:1,closed:2}}));
  assert.throws(() => project({...snapshot, models:[{...row,holdout:{tasks:1,attempts:1}}]}));
  assert.throws(() => project({...snapshot, models:[row,row]}));
  assert.throws(() => project({...snapshot,models:[{...row,all:{...row.all,scores:{...row.all.scores,Q:null}}}]}));
});

test('После открытия доступна только публикация с зафиксированным составом', () => {
  const fixed = {...bank,status:'open',integrity:{holdout_digest:'digest'}};
  const publication = {release:'bank',integrity:fixed.integrity,models:[{
    ...row,reasoning_efforts:{high:4},quantization_by_request:{unknown:4},requested_quantization:'fp8',
  }]};
  const [m] = summaryRows(fixed, publication, catalog);
  assert.equal(m.effort,'high');
  assert.equal(m.quantization,'нет данных');
  assert.equal(m.requestedQuantization,'fp8');
  assert.equal(m.tokens,35);
  assert.deepEqual(summaryRows(fixed, null, catalog), []);
  assert.throws(() => summaryRows(fixed, {...snapshot,integrity:fixed.integrity}, catalog));
  assert.throws(() => project(publication));
});

test('При равном округлённом Q места задаёт реестр харнесса', () => {
  const models = [{...row, model_key:'second'}, row];
  const rows = summaryRows(bank, {...snapshot,models}, {...catalog,second:catalog.test});
  assert.deepEqual(rows.map(m => [m.id,m.rank]), [['second',1],['test',2]]);
});

test('В превью переходят только публичные показатели', () => {
  const [m] = project({...snapshot,models:[{...row,preview:{...row.preview,trace:'private'}}]});
  assert.equal('trace' in m.preview,false);
  assert.equal(m.preview.code_tokens,13);
});

test('model index excludes code and traces and counts both attempts', () => {
  const runs = [3,null].map((Q,index) => ({ index, scores:{Q}, detail:{code:'BSL',trace:[]} }));
  const project = tasks => projectModel('digest',tasks,['open'],{open:{name:'Task'}});
  const [index,details] = project([{id:'open',runs}]);
  assert.deepEqual(index.data[0].stats,{Q:1.5,spread:null});
  assert.ok(index.data[0].runs.every(r => !('detail' in r)));
  assert.deepEqual(details.data,runs.map(r => r.detail));
  assert.throws(() => project([{id:'hidden',runs}]));
  assert.throws(() => project([{id:'open',runs:[...runs].reverse()}]));
  assert.throws(() => project([{id:'open',runs},{id:'hidden',runs}]));
});

test('Аналитика только в карточке и по всем попыткам', () => {
  const analytics = {outcomes:{solved:1,compile:3},search:{stops:{no_calls:4}}};
  const source = {...snapshot, models:[{...row,analytics}]};
  assert.equal(project(source)[0].report,undefined);
  assert.deepEqual(summaryRows(bank,source,catalog,true)[0].report.outcomes,analytics.outcomes);
  analytics.outcomes.compile--;
  assert.throws(()=>project(source),/Аналитика/);
});

test('Срезы по квантованию используют только ответ API, расходы считаются на попытку', () => {
  const [m] = project({...snapshot,models:[{...row,advertised_quantization:'fp8',catalog_date:'2026-12-21'}]});
  const fields = Object.fromEntries(fieldsFor([m]).map(f=>[f.key,f.read]));
  assert.equal(m.advertisedQuantization,'fp8');
  assert.equal(fields.quant(m),'нет данных');
  assert.equal(fields.time(m),'нет данных');
  assert.equal(fields.tokens({...m,tokens:m.attempts*20000-1}),'low');
  assert.equal(fields.tokens({...m,tokens:m.attempts*20000}),'high');
  assert.equal(fields.coverage({...m,coverage:null}),'нет данных');
  assert.equal(fields.limit({...m,attempts:52,metrics:{limits:19}}),'high');
});

test('Индекс открытых решений содержит теги и первую диагностику без кода и трассы', () => {
  const runs = [
    {index:0,scores:{Q:1},detail:{outcome:'compile',tests:{compile_errors:['Ошибка','Другая']},code:'BSL'}},
    {index:1,scores:{Q:null},detail:{outcome:'token_limit',meta:{tokens_reasoning:900},trace:['tool']}},
  ];
  const [index] = projectModel('digest',[{id:'open',runs}],['open'],{open:{tags:{skill:['запрос']}}});
  const [task]=index.data;
  assert.deepEqual(task.skill,['запрос']);
  assert.deepEqual(task.runs,[
    {index:0,scores:{Q:1},outcome:'compile',issue:'Ошибка'},
    {index:1,scores:{Q:null},outcome:'token_limit',reasoning:900},
  ]);
});

test('Карта открытых задач разделяет попытки и учитывает нулевой вклад без кода', () => {
  const data=attemptMatrix([{id:'one',name:'One'},{id:'two',name:'Two'}],
    [8,4].map(Q=>[{id:'T1',name:'Task',stats:{Q:Q/2},runs:[
      {scores:{Q},outcome:'solved',checks:[5,5],issue:'Не экспортировать'},
      {scores:{Q:null},outcome:'token_limit'},
    ]}]));
  assert.deepEqual(data.models.map(m=>m.id),['one:1','one:2','two:1','two:2']);
  const [task]=data.tasks;
  assert.equal(task.n,4);
  assert.equal(task.solved,2);
  assert.equal(task.avg.Q,'3.00');
  assert.deepEqual(task.cells.map(c=>c.Q),[8,null,4,null]);
  assert.ok(!JSON.stringify(data).includes('Не экспортировать'));
});
