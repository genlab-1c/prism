import test from 'node:test';
import assert from 'node:assert/strict';
import { officialRows, summaryRows } from './official.mjs';

const bank = {id:'bank', status:'collecting', tasks:['open'], holdout:{count:1,target:1}, open_target:1};
const catalog = {test:{name:'Model', vendor:'vendor', released:'2026-01-02', weights:'open'}};
const row = {
  model_key:'test', provider:'openrouter', inference:'coreweave', reasoning:'medium',
  scores:{Q:4,S:9,M:4,O:null,P:1}, attempts:4, solved:1, accepted:0, axes_done:8, axes_total:14,
  preview:{search_tokens:22, code_tokens:13, pairs:1, spread:0, successes:[0,1,1]},
};
const snapshot = {release:'bank', open:1, closed:1, models:[row]};
const project = s => summaryRows(bank, [], s, catalog, v => v);

test('Активный банк использует каталог и только совместимую сводку', () => {
  const [m] = project(snapshot);
  assert.equal(m.name, 'Model');
  assert.equal(m.inference, 'CoreWeave');
  assert.equal(m.effort, 'medium');
  assert.equal(m.tokens, 35);
  assert.equal(m.spread, 0);
  assert.equal(m.coverage, 8/14);
  assert.equal(m.O, null);
  assert.deepEqual(project({...snapshot, closed:2}), []);
  assert.throws(() => project({...snapshot, models:[{...row,tokens:22}]}));
  assert.throws(() => project({...snapshot, models:[row,row]}));
});

test('После фиксации банка данные берутся из публикации с сохранением профиля', () => {
  const fixed = {...bank,status:'fixed',integrity:{holdout_digest:'digest'}};
  const part = {tasks:1,attempts:2};
  const records = officialRows(fixed, {release:'bank',integrity:fixed.integrity,models:[{
    ...row, open:part,holdout:part,all:{...row,tasks:2,coverage:8/14},
    reasoning_efforts:{high:4},quantization_by_request:{unknown:4},requested_quantization:'fp8',
  }]});
  const [m] = summaryRows(fixed, records, snapshot, catalog, v => v);
  assert.equal(m.effort,'high');
  assert.equal(m.quantization,'нет данных');
  assert.equal(m.requestedQuantization,'fp8');
  assert.equal(m.tokens,35);
  assert.deepEqual(summaryRows(fixed, [], snapshot, catalog, v => v), []);
});

test('Места активного банка зависят от Q до округления для экрана', () => {
  const models = [row, {...row, model_key:'second', scores:{...row.scores,Q:4.0001}}];
  const rows = summaryRows(bank, [], {...snapshot,models}, {...catalog,second:catalog.test}, v => v);
  assert.deepEqual(rows.map(m => [m.id,m.rank]), [['second',1],['test',2]]);
  assert.equal(models[0], row);
  assert.throws(() => project({...snapshot,models:[{...row,scores:{...row.scores,Q:null}}]}));
});

test('В превью переходят только публичные показатели', () => {
  const [m] = project({...snapshot,models:[{...row,preview:{...row.preview,trace:'private'}}]});
  assert.equal('trace' in m.preview,false);
  assert.equal(m.preview.code_tokens,13);
});
