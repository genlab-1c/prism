import React from 'react';
import { Hint } from '../chrome/Hint.jsx';
import { tips } from '../leaderboard/columns.jsx';
import { outcomes, stability, filters, matchIndex } from '../../lib/attemptFilters.js';

const colors = {
  compile:'var(--danger)', runtime:'#e48848', wrong:'var(--axis-p)',
  token_limit:'var(--axis-s)', refused:'var(--ink-300)', solved:'var(--axis-o)',
  both:'var(--axis-o)', once:'var(--axis-p)', neither:'var(--ink-300)',
};
const percent = new Intl.NumberFormat('ru-RU',{style:'percent',maximumFractionDigits:1});

function TrialRow({kind,n,total,tasks,choose}) {
  const first = n && tasks.find(t=>matchIndex(t,kind)>=0);
  const fraction = n/total;
  const content = <>
    <span>{filters[kind]}</span>
    <span className="mo-track" aria-hidden="true"><i style={{width:100*fraction+'%',background:colors[kind]}}/></span>
    <b>{n}</b>
    <span className="mo-percent">{percent.format(fraction)}</span>
    <span aria-hidden="true" className="mo-arrow">{first ? '→' : null}</span>
  </>;
  return first ? <button className="mo-row" onClick={()=>choose(first.id,matchIndex(first,kind),kind)}
    aria-label={filters[kind]+', '+n+' из '+total+'. Посмотреть открытые решения'}>{content}</button>
    : <div className="mo-row">{content}</div>;
}

export function TrialOverview({model,tasks,choose}) {
  const {outcomes:counts,all} = model.report;
  const keys = Object.keys(outcomes).filter(k=>k!=='refused' || counts[k])
    .sort((a,b)=>(counts[b] || 0)-(counts[a] || 0));
  return <section className="mo-overview" aria-label="Результаты по всему банку">
    <div className="mo-columns">
      <section>
        <h2>Где модель ошибается</h2>
        <p>Попытки по всему банку · {model.attempts}</p>
        {keys.map(kind=><TrialRow key={kind} kind={kind} n={counts[kind] ?? 0}
          total={model.attempts} tasks={tasks} choose={choose}/>)}
      </section>
      <section>
        <h2>Стабильность решений</h2>
        <p>По две попытки на каждую из {all.tasks} задач</p>
        {model.preview.successes && Object.keys(stability).map((kind,i)=>
          <TrialRow key={kind} kind={kind} n={model.preview.successes[i]}
            total={all.tasks} tasks={tasks} choose={choose}/>)}
        <div className="mo-spread">
          <Hint focusable text={tips.spread}>Средний разброс ΔQ <b>{model.spread?.toFixed(2) ?? '—'}</b></Hint>
          <Hint focusable text="Задачи, у которых обе попытки получили балл Q. Отказ или лимит без кода не образует измеренную пару.">Сопоставимых пар <b>{model.pairs} / {all.tasks}</b></Hint>
        </div>
      </section>
    </div>
    <p className="mo-note"><span aria-hidden="true">→</span> Выберите строку со стрелкой, чтобы посмотреть примеры из открытых задач.</p>
  </section>;
}
