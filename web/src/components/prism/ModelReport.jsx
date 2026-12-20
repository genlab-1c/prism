import React from 'react';
import { TrialOverview } from './TrialOverview.jsx';
import { SkillPanel } from './ModelPanels.jsx';
import { num, mean, percent, tools, stops } from './Attempts.jsx';

export const sections = {
  overview:'Обзор', solutions:'Решения', search:'Поиск метаданных',
  usage:'Эффективность', passport:'Паспорт прогона',
};
const count = n => n == null ? '—' : num(n);
const score = n => n == null ? '—' : n.toFixed(2);
const usd = n => n == null ? '—' : '$'+n.toFixed(6);
const sum = obj => Object.values(obj).reduce((a,b)=>a+b,0);

function Facts({title, rows, children}) {
  return <section className="md-box"><h2>{title}</h2>
    <dl className="mr-facts">{rows.map(([key,value]) =>
      <div key={key}><dt>{key}</dt><dd>{value ?? 'нет данных'}</dd></div>)}</dl>
    {children}
  </section>;
}

function Bars({title, data, labels, note}) {
  const total = sum(data);
  return <section className="md-box"><h2>{title} · {total}</h2><p>{note}</p>
    {Object.entries(data).sort((a,b)=>b[1]-a[1]).map(([key,n]) =>
      <div key={key} className="mr-bar"><div className="md-line"><span>{labels[key] || 'Прочее'}</span>
        <b>{n} · {percent(n/total)}</b></div><div className="md-track"><i style={{width:percent(n/total)}}/></div></div>)}
  </section>;
}

function Search({model,tasks}) {
  const {search:s,stages} = model.report;
  const n = sum(s.tools);
  const groups = [[1,3],[4,6],[7,9],[10,Infinity]];
  return <>
    <div className="md-pair">
      <Bars title="Завершение поиска" data={s.stops} labels={stops} note="Одна причина на каждое испытание."/>
      <Bars title="Инструменты" data={s.tools} labels={tools} note="За один раунд модель может вызвать несколько инструментов."/>
    </div>
    <div className="md-pair">
      <Facts title="Глубина поиска" rows={[
        ['Запросы к модели',stages.metadata.requests],
        ['Запросов на попытку',(stages.metadata.requests/model.attempts).toFixed(1)],
        ['Загружено структур за все попытки',count(s.objects)],
        ['Повторы вызовов',n ? s.repeats+' · '+percent(s.repeats/n) : '—'],
        ['Лимит раундов',s.limits.rounds],['Лимит структур',s.limits.structures],
      ]}/>
      <section className="md-box"><h2>Раунды и качество</h2>
        <p>Открытые задачи. Средний вклад попытки в Q с учётом нулей за отсутствие решения. Связь не доказывает причинность.</p>
        <div className="md-usage"><table><thead><tr><th>Раундов</th><th>Попыток</th><th>Средний Q</th></tr></thead>
          <tbody>{groups.map(([min,max])=>{
            const runs = tasks?.flatMap(t=>t.runs).filter(r=>r.rounds>=min && r.rounds<=max) || [];
            return <tr key={min}><td>{min}{max===Infinity ? '+' : '–'+max}</td>
              <td>{runs.length}</td><td>{runs.length ? score(mean(runs.map(r=>r.scores.Q ?? 0))) : '—'}</td></tr>;
          })}</tbody></table></div>
      </section>
    </div>
  </>;
}

function Efficiency({model}) {
  const {stages,all,median_seconds} = model.report;
  const {metadata:a,code:b} = stages;
  const both = key => a[key]==null || b[key]==null ? null : a[key]+b[key];
  const metrics = [['Запросы API','requests'],['Вход','input'],['Из кеша','cached'],['Выход','output'],
    ['Рассуждения','reasoning'],['Время запросов, с','seconds'],['Списано API','usd',usd]];
  return <>
    <section className="md-box"><h2>Расходы за прогон</h2>
      <p>Кешированные токены входят во вход, рассуждения входят в выход. Время запросов суммируется и может включать параллельную работу.</p>
      <div className="md-scroll md-usage mr-table"><table><thead><tr><th>Показатель</th><th>Поиск</th><th>Генерация</th><th>Всего</th></tr></thead>
        <tbody>{metrics.map(([label,key,fmt=count])=><tr key={key}><td>{label}</td><td>{fmt(a[key])}</td><td>{fmt(b[key])}</td><td>{fmt(both(key))}</td></tr>)}</tbody>
      </table></div>
    </section>
    <div className="md-pair">
      <Facts title="Стоимость" rows={[
        ['По данным API',all.cost_source==='api' ? usd(all.cost_usd) : '—'],
        ['По тарифу',usd(all.cost_source==='api' ? all.estimated_cost_usd : all.cost_usd)],
        ['Средняя за попытку'+(all.cost_source==='api'?'':' · расчёт'),all.cost_usd==null?'—':usd(all.cost_usd/model.attempts)],
        ['Медиана времени попытки',median_seconds==null ? '—' : median_seconds.toFixed(1)+' с'],
      ]}/>
      <Facts title="Структура расхода токенов" rows={[
        ['Поиск от общего расхода',model.tokens ? percent(model.preview.search_tokens/model.tokens) : '—'],
        ['Кеш от входа',both('input') && both('cached')!=null ? percent(both('cached')/both('input')) : '—'],
        ['Рассуждения в выходе поиска',a.output && a.reasoning!=null ? percent(a.reasoning/a.output) : '—'],
        ['Рассуждения в выходе генерации',b.output && b.reasoning!=null ? percent(b.reasoning/b.output) : '—'],
      ]}/>
    </div>
  </>;
}

function Passport({model:m}) {
  const r = m.report;
  const total = r.stages.metadata.requests+r.stages.code.requests;
  return <div className="md-pair">
    <Facts title="Модель и маршрут" rows={[
      ['Разработчик',m.family],['Выпуск модели',m.released],['Веса',({open:'открытые',proprietary:'закрытые'})[m.weights]],
      ['Провайдер',m.provider],['Инференс',m.inference],
      ['Подтверждено запросов',r.status==='direct' ? 'прямой API' : r.verified+' / '+total],
      ['Квантование',m.quantization || null],['Различных отпечатков сервера',r.fingerprints],
    ]}/>
    <Facts title="Условия эксперимента" rows={[
      ['Банк',r.release],['Дата запуска',m.preview.date],['Испытаний на задачу',m.attempts/r.all.tasks],
      ['Рассуждения',m.effort],['Температура',m.preview.temperature],['Seed',r.seed],
      ['Лимит вывода за раунд поиска',count(r.stages.metadata.limit)],['Лимит вывода решения',count(m.preview.max_tokens)],
      ['Профиль SMOP',r.profile],['Версия методики',r.constitution],['Протокол',r.protocol],
    ]}/>
  </div>;
}

function Overview({model:m,tasks,choose}) {
  const {open,holdout,all} = m.report;
  const tags = [...new Set(tasks.flatMap(t=>t.platform || []))];
  const profile = Object.fromEntries(tags.map(tag=>{
    const group = tasks.filter(t=>t.platform.includes(tag));
    return [tag,{n:group.length,total:tasks.length,value:mean(group.map(t=>t.stats.Q))}];
  }));
  tags.sort((a,b)=>profile[b].n-profile[a].n || a.localeCompare(b,'ru'));
  const bins = [0,0,0,0,0];
  for (const task of tasks) bins[Math.min(4,Math.floor(task.stats.Q/2))]++;
  return <>
    <TrialOverview model={m} tasks={tasks} choose={choose}/>
    <section className="md-box"><h2>Результаты по составу банка</h2>
      <div className="md-scroll md-usage mr-table"><table><thead><tr>{['Задачи','Попытки','Решено','S','M','O','P','Q'].map(k=><th key={k}>{k}</th>)}</tr></thead>
        <tbody>{[['Открытые',open],['Закрытые',holdout],['Все',all]].map(([label,g])=>
          <tr key={label}><td>{label} · {g.tasks}</td><td>{g.attempts}</td><td>{g.solved}</td>
          {[...'SMOPQ'].map(k=><td key={k}>{score(g.scores[k])}</td>)}</tr>)}</tbody></table></div>
      <p>Прочерк означает, что ось не измерена. Каждая задача имеет одинаковый вес в Q.</p>
    </section>
    <section className="md-box"><h2>Карта открытых задач</h2>
      <p>Балл Q по каждой попытке. Нажмите на ячейку, чтобы открыть решение и диагностику.</p>
      <div className="md-scroll"><div className="md-matrix mr-heat" style={{gridTemplateColumns:'80px repeat('+tasks.length+', minmax(46px,1fr))'}}>
        <span>Задача</span>{tasks.map(t=><span key={t.id} title={t.name}>{t.id.split('-').pop()}</span>)}
        {[0,1].map(i=><React.Fragment key={i}><span>Попытка {i+1}</span>{tasks.map(t=>{
          const q = t.runs[i].scores.Q;
          return <button key={t.id} aria-label={t.name+', попытка '+(i+1)+', Q '+(q ?? 'не измерен')} onClick={()=>choose(t.id,i)}
            style={{background:q==null ? undefined : 'color-mix(in srgb, '+(q<5?'var(--danger)':'var(--axis-o)')+' '+(9+Math.abs(q-5)*4)+'%, var(--surface))'}}>{score(q)}</button>;
        })}</React.Fragment>)}
      </div></div>
    </section>
    <section className="md-box"><h2>Распределение Q по открытым задачам</h2>
      <p>Для каждой задачи берём среднее двух попыток. Верхняя граница включена только в последний интервал.</p>
      <div className="mr-hist">{bins.map((n,i)=><div key={i}>
        <b>{n}</b><div style={{height:Math.round(70*n/Math.max(...bins))}}/><small>{i*2}–{i*2+2}</small>
      </div>)}</div>
    </section>
    {tags.length>0 && <section className="md-box"><SkillPanel flat title="Механизмы платформы" sub="Средний Q открытых задач по тегам. Одна задача может включать несколько механизмов."
      cols={tags} labels={Object.fromEntries(tags.map(t=>[t,t.replaceAll('-',' ')]))} profile={profile}/></section>}
  </>;
}

export function ModelReport(props) {
  if (props.section==='usage') return <Efficiency {...props}/>;
  if (props.section==='passport') return <Passport {...props}/>;
  if (!props.tasks) return <p>{props.error ? 'Не удалось загрузить результаты.' : 'Загружаем результаты…'}</p>;
  return props.section==='search' ? <Search {...props}/> : <Overview {...props}/>;
}
