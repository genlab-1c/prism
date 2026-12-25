import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { fileURLToPath } from 'node:url';
import { bank11 } from './open-models.mjs';
import { openStandings } from './open-standings.mjs';

const current = bank11(fileURLToPath(new URL('../../', import.meta.url)));
const community = [{
  release:current.bank.id, tasks:current.bank.tasks.map(t => t.split('/').pop().split('_')[0]).sort(),
  model:'naparnik-public-api', provider:'Public API', source:'https://github.com/genlab-1c/prism/pull/28',
  attempts:2*current.bank.tasks.length, solved:0, accepted:0, axes_done:1, axes_total:2,
  scores:{Q:0,S:0,M:0,O:null,P:null},
}];

test('На открытых задачах канал Напарника указан отдельно от имени', () => {
  const row = openStandings(current, community).find(m => m.communitySource);
  assert.equal(row.name, '1С:Напарник');
  assert.equal(row.family+' · '+row.provider, '1С · Public API');
});

test('Открытая выборка не меняет полную сводку и не наследует её расход', () => {
  const before = structuredClone(current.models);
  const rows = openStandings(current, community);
  assert.deepEqual(current.models, before);
  for (const [i,row] of rows.entries()) {
    assert.equal(row.rank, i+1);
    assert.equal(row.attempts, current.bank.tasks.length * 2);
    assert.equal(row.tokens, null);
    if (i) assert.ok(rows[i-1].qOverall >= row.qOverall);
  }
  for (const row of rows.filter(m => !m.communitySource)) {
    const tasks = JSON.parse(fs.readFileSync(current.results+'/details/'+current.bank.id+'/'+row.slug+'.json'));
    const runs = tasks.flatMap(t => t.runs);
    assert.equal(row.passed, runs.filter(r => r.scores.M === 10).length);
    assert.ok(Math.abs(row.qOverall - runs.reduce((n,r) => n+(r.scores.Q ?? 0),0)/runs.length) < 0.000051);
  }
});

test('Прогон на другом наборе задач исключается даже при той же длине', () => {
  const other = structuredClone(community);
  for (const entry of other) entry.tasks[0] = 'other';
  assert.equal(openStandings(current, other).length, current.models.length);
  assert.deepEqual(openStandings({...current,models:[]},community),[]);
});

test('Закрытая выборка использует только агрегаты и исключает Community', () => {
  const rows = openStandings(current, community, 'holdout');
  const {bank,results} = current;
  const file = bank.status === 'collecting'
    ? 'collecting/'+bank.id+'/'+bank.tasks.length+'-'+bank.holdout.count+'.json'
    : 'public/'+bank.id+'.json';
  const published = JSON.parse(fs.readFileSync(results+'/'+file));
  assert.equal(rows.length, current.models.length);
  for (const [i,row] of rows.entries()) {
    const stats = published.models.find(m => m.model_key === row.id).holdout;
    assert.equal(row.qOverall,stats.scores.Q);
    assert.equal(row.attempts,bank.holdout.count*2);
    assert.equal(row.rank,i+1);
    if (i) assert.ok(rows[i-1].qOverall >= row.qOverall);
    assert.equal(row.slug,null);
    assert.equal(row.spread,null);
    assert.equal(row.communitySource,undefined);
  }
});
