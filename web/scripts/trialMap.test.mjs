import test from 'node:test';
import assert from 'node:assert/strict';
import { frequentProblems, funnelFor } from '../src/lib/trialMap.js';

test('Воронка учитывает все исходы, включая отказ и лимит без кода',()=>{
  const counts={solved:1,compile:2,runtime:3,wrong:4,token_limit:5,refused:6};
  const f=funnelFor(counts,21);
  assert.equal(Object.values(f.buckets).reduce((a,b)=>a+b),f.n);
  assert.equal(f.buckets['лимит ответа'],5);
  assert.equal(f.buckets['отказ'],6);
});

test('Для повторяющихся ошибок считаются попытки, ссылка ведёт к первому примеру',()=>{
  const tasks=[
    {id:'a',runs:[{index:0,accepted:true,outcome:'solved'},{index:1,outcome:'compile',issue:'Ошибка'}]},
    {id:'b',runs:[{index:0,outcome:'token_limit',reasoning:32},{index:1,outcome:'compile',issue:'Ошибка'}]},
    {id:'c',runs:[{index:0,outcome:'token_limit',reasoning:48},{index:1,outcome:'wrong'}]},
  ];
  const rows=frequentProblems(tasks,r=>r.issue);
  assert.equal(rows.length,2);
  assert.deepEqual(rows[0],{message:'Ошибка',task:'a',index:1,count:2});
  assert.equal(rows[1].count,2);
  assert.equal(rows[1].task,'b');
});
