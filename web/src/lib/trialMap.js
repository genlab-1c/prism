// Порядок и цвета общие для воронки исходов и карты попыток.
export const trialOutcomes = {
  solved:['решено','var(--axis-o)'],
  wrong:['неверный ответ','#d8b13e'],
  runtime:['ошибка выполнения','#dd7a3b'],
  compile:['не компилируется','var(--danger)'],
  token_limit:['лимит ответа','var(--axis-s)'],
  refused:['отказ','var(--ink-400)'],
};

export function funnelFor(counts,n) {
  return {n,buckets:Object.fromEntries(Object.entries(trialOutcomes).map(([key,[label]])=>[label,counts[key]??0]))};
}

// Один исход на попытку. Различающиеся затраты токенов не дробят один тип сбоя.
export function frequentProblems(tasks,diagnostic) {
  const groups=new Map();
  for (const task of tasks) for (const run of task.runs) {
    if (run.accepted) continue;
    const message = run.outcome==='token_limit' ? 'Лимит ответа исчерпан без решения' :
      run.outcome==='solved' || run.issue ? diagnostic(run) : trialOutcomes[run.outcome]?.[0];
    if (!message) continue;
    const group=groups.get(message) ?? {message,task:task.id,index:run.index,count:0};
    group.count++;
    groups.set(message,group);
  }
  return [...groups.values()].filter(g=>g.count>1).sort((a,b)=>b.count-a.count).slice(0,3);
}
