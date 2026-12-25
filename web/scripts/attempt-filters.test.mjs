import test from 'node:test';
import assert from 'node:assert/strict';
import { matchIndex, filteredTasks } from '../src/lib/attemptFilters.js';
import { projectModel } from './open-models.mjs';

const run = (index,outcome,Q) => ({
  index, scores:{Q,M:outcome==='solved' ? 10 : Q===null ? null : 0},
  detail:{outcome,code:'BSL',trace:[]},
});
const [index] = projectModel('digest',[
  {id:'a',runs:[run(0,'compile',3),run(1,'token_limit',null)]},
  {id:'b',runs:[run(0,'runtime',2),run(1,'solved',8)]},
  {id:'c',runs:[run(0,'solved',9),run(1,'solved',9)]},
],['a','b','c'],{a:{},b:{},c:{}});
const tasks = index.data;

test('Фильтр открывает соответствующую попытку без загрузки кода',()=>{
  const [a,b] = tasks;
  assert.equal(matchIndex(a,'token_limit'),1);
  assert.equal(matchIndex(a,'compile'),0);
  assert.equal(matchIndex(b,'solved'),1);
  assert.equal(matchIndex(b,'runtime'),0);
  assert.equal(filteredTasks(tasks,'refused').length,0);
  assert.ok(!JSON.stringify(tasks).includes('BSL'));
});
test('Стабильность строится по задачам, разброс требует двух оценок',()=>{
  const [a,b,c] = tasks;
  assert.deepEqual(filteredTasks(tasks,'both'),[c]);
  assert.deepEqual(filteredTasks(tasks,'once'),[b]);
  assert.deepEqual(filteredTasks(tasks,'neither'),[a]);
  assert.deepEqual(filteredTasks(tasks,'spread'),[b,c,a]);
  assert.deepEqual(filteredTasks(tasks,'all'),[a,b,c]);
});
