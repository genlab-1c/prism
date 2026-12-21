import React from 'react';
import { ConfigView } from './ConfigView.jsx';
import { PanelDivider } from './PanelDivider.jsx';
import { FilterDropdown } from '../chrome/FilterDropdown.jsx';
import { Segmented } from '../leaderboard/ProfileGrid.jsx';
import { ErrorTrace, CodePane, PaneHead, TaskItem, MobileTaskPicker } from './SolutionPane.jsx';
import { useMediaQuery } from '../../lib/useMediaQuery.js';
import { ScoreVector } from './ScoreVector.jsx';
import { Tag } from '../core/Tag.jsx';
import { CodeTab, CodeView, GenParams, ScoreBreakdown } from './ModelPanels.jsx';

const root = import.meta.env.BASE_URL + 'data/';
export const num = n => Math.round(n).toLocaleString('ru-RU');
export const mean = xs => xs.reduce((a,b) => a+b,0) / xs.length;
import { formatCost as price } from '../../lib/insights.js';
export { price };
export const percent = n => Math.round(n * 1000) / 10 + '%';
const total = (runs, key) => runs.reduce((n,r) => n + r[key], 0);
export const tools = { list_objects:'Список объектов', search_objects:'Поиск', get_object_structure:'Структура', get_object_structures:'Структуры', finish_research:'Завершение' };
export const stops = { finish_research:'Поиск завершён моделью', object_limit:'Лимит объектов', round_limit:'Лимит раундов', no_calls:'Модель прекратила вызовы' };
import { outcomes, filters, matchIndex, filteredTasks } from '../../lib/attemptFilters.js';

export function delta(task) {
  return task.stats?.spread ?? null;
}

export function useFile(path) {
  const [state,set] = React.useState({});
  React.useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    const url = root + (path === 'tasks_11' ? '' : 'prism-1.1/') + path + '.json';
    fetch(url, { signal:controller.signal }).then(r => {
      if (!r.ok) throw Error(r.status);
      return r.json();
    }).then(data => { if (!controller.signal.aborted) set({path,data}); }).catch(() => {
      if (!controller.signal.aborted) set({path,error:true});
    });
    return () => controller.abort();
  }, [path]);
  return state.path === path ? [state.data,state.error] : [];
}

export function usageTotals(runs) {
  const sum = k => total(runs,k);
  const input = sum('context_tokens_input'), output = sum('context_tokens_output');
  const codeIn = sum('tokens_input'), codeOut = sum('tokens_output');
  const tokens = input+output+codeIn+codeOut;
  const share = tokens ? (input+output) / tokens : null;
  const details = [
    ['Поиск',input,output,sum('context_elapsed_time'),sum('context_cost')],
    ['Код',codeIn,codeOut,sum('elapsed_time'),sum('cost_total')],
  ];
  return {details,share,tokens,rounds:sum('rounds'),calls:sum('calls'),objects:sum('objects'),duplicates:sum('duplicates')};
}

export function Usage({runs, totals=usageTotals(runs), showShare=true}) {
  const {details,share,tokens,rounds,calls,objects,duplicates}=totals;
  return <div className="md-usage">
    {showShare && share!=null && <>
    <div className="md-line"><b>Поиск {percent(share)}</b><span>Генерация {percent(1-share)}</span></div>
    <div className="md-track"><i style={{width:percent(share)}} /></div>
    </>}
    <div className="md-scroll"><table>
      <thead><tr>{['Этап','Вход','Выход','Время','Цена'].map(k => <th key={k}>{k}</th>)}</tr></thead>
      <tbody>{details.map(([label,i,o,time,cost]) => <tr key={label}>
        <td>{label}</td><td>{num(i)}</td><td>{num(o)}</td><td>{time.toFixed(1)} с</td><td>{price(cost)}</td>
      </tr>)}</tbody>
    </table></div>
    <p>{num(tokens)} токенов · {rounds} раундов · {calls} вызовов · {objects} загрузок объектов</p>
    {runs.some(r=>r.cost_source==='estimate') && <small>Стоимость рассчитана по тарифу.</small>}
    {duplicates > 0 && <small>Повторных вызовов с отметкой в трассе — {duplicates}</small>}
  </div>;
}

export function Trace({ detail, run, onObject }) {
  const counts = Object.keys(tools).filter(k => k !== 'finish_research').map(k =>
    [k,detail.trace.filter(e => e.name === k).length]).filter(([,n])=>n);
  return <div className="md-trace">
    <p>{counts.map(([k,n]) => tools[k] + ' · ' + n).join('  /  ')}</p>
    {detail.trace.map((e,i) => e.kind === 'model' ?
      <div key={i} className="md-round"><b>Раунд {e.iteration}</b> · вход {num(e.tokens_input)} · выход {num(e.tokens_output)} · {e.elapsed_time.toFixed(2)} с{e.finish_reason === 'length' && <strong> · Достигнут лимит ответа</strong>}</div> :
      e.kind === 'tool' ? <details key={i}>
        <summary>{e.name}({e.arguments?.name ?? e.arguments?.names?.join?.(', ') ?? e.arguments?.query ?? e.arguments?.kind ?? ''})
          {e.duplicate && ' · повтор'} {e.elapsed_time != null && ' · ' + (e.elapsed_time*1000).toFixed(2) + ' мс'}</summary>
        {onObject && detail.loaded.filter(name=>e.arguments?.name===name || e.arguments?.names?.includes?.(name))
          .map(name=><button type="button" className="ix-object" key={name} onClick={()=>onObject(name)}>{name}</button>)}
        <pre>{JSON.stringify(e.arguments,null,2)}</pre>
        {e.name !== 'finish_research' && <pre>{e.result ?? 'Результат вызова не сохранён.'}</pre>}
      </details> : <p key={i}>Ошибка запроса · раунд {e.iteration}</p>)}
    <p>{stops[detail.meta.context_stop] ?? (detail.trace.some(e => e.name === 'finish_research') ? stops.finish_research : 'Причина завершения не сохранена')}</p>
    <div className="md-round">Генерация кода · вход {num(run.tokens_input)} · выход {num(run.tokens_output)} · {run.elapsed_time.toFixed(1)} с</div>
  </div>;
}

export function breakdown(scores,d) {
  const tests = d.tests;
  const reasons = {
    gated_by_m:'Балл M ниже порога для запуска нагрузки',
    no_execution_profile:'Для задачи не предусмотрена проверка нагрузки',
    candidate_error:outcomes[d.outcome],
    generation_failed:outcomes[d.outcome],
  };
  const checks = tests.total ? tests.passed + ' из ' + tests.total + ' тестов пройдено' : 'Тесты не запущены';
  const lines = [...new Set(tests.compile_error_lines || [])];
  return [
    ['S',scores.S === 10 ? 'Компилируется без ошибок' : 'Синтаксис',
      lines.length ? 'Строки ' + lines.join(', ') + ' · ' + (tests.compile_errors?.[0] || 'ошибка компиляции') : d.syntax.errors?.[0] || 'Проверка модуля в 1С'],
    ['M',scores.M === 10 ? 'Все функциональные тесты пройдены' : 'Функциональные тесты',d.errors.length ? checks + ' · ' + d.errors[0].message : checks],
    ['O','Оптимальность',Object.entries(d.profiles).filter(([,p])=>p.score!=null)
      .map(([k,p]) => profileName(k,p) + ' · ' + p.score).join(' / ') || 'Нет данных профиля'],
    ['P','Работа с платформой',d.platform.judged ? 'Без ошибок платформы ' + d.platform.clean + '/' + d.platform.judged : 'Проверка платформы'],
  ].map(([ax,head,metric]) => {
    const score = scores[ax];
    const reason = reasons[d.unmeasured[ax]] ?? 'Нет измерения';
    return {ax,head,score,metric:score == null ? reason : metric,
      tag:score == null ? 'na' : score === 10 ? 'full' : 'minus'};
  });
}

function profileName(key,p) {
  if (key === 'background') return 'Фоновые данные';
  return ['sdbl','reg_reads'].includes(p.metric) ? 'Обращения к СУБД' : 'Обработанные строки';
}

export function Load({ profiles }) {
  const measured = Object.entries(profiles).filter(([,p]) => p.sizes?.length > 1 && p.counts?.length === p.sizes.length);
  if (!measured.length) return <p>Замеров нагрузки нет.</p>;
  return measured.map(([key,p]) => <div className="md-usage ix-load" key={key}>
    <p><b>{profileName(key,p)}</b> · балл {p.score ?? '—'} · показатель роста {p.growth?.toFixed(2) ?? '—'}</p>
    <table aria-label={profileName(key,p)}>
      <thead><tr><th>Размер профиля</th>{p.sizes.map((size,i)=><th key={i} scope="col">{num(size)}</th>)}</tr></thead>
      <tbody><tr><th scope="row">{['sdbl','reg_reads'].includes(p.metric) ? 'Обращения к СУБД' : 'Строки'}</th>
        {p.counts.map((count,i)=><td key={i}>{count==null?'—':num(count)}</td>)}</tr></tbody>
    </table>
  </div>);
}

export function TestResults({ d, r }) {
  const tests = d.tests;
  return <div className="md-tests">
    <h3>Функциональные тесты</h3>
    {tests.total ? <>
      <div className="md-line"><b>Пройдено {tests.passed} из {tests.total}</b>
        <span>Не пройдено {tests.total-tests.passed}</span></div>
      <div className="md-track"><i style={{width:percent(tests.passed/tests.total)}} /></div>
      <p>{outcomes[d.outcome]}. Оценка логики — {r.scores.M.toFixed(2)} из 10.</p>
      {d.errors.map(({tests,message,line},i)=><p key={i}><b>Тесты {tests.join(', ')} · строка {line}</b><br/>{message}</p>)}
      {d.platform.judged > 0 && <p>Проверки без ошибок платформы — {d.platform.clean} из {d.platform.judged}.</p>}
    </> : <p>Тесты не запущены. {outcomes[d.outcome]}.</p>}
  </div>;
}

function FullView({title,children}) {
  const dialog = React.useRef(null);
  const [open,setOpen] = React.useState(false);
  return <>
    <button className="md-expand" onClick={()=>{setOpen(true); dialog.current.showModal();}}>⛶ На весь экран</button>
    <dialog ref={dialog} className="md-full" aria-label={title} onClose={()=>setOpen(false)}>
      <div className="md-runbar"><b>{title}</b>
        <button onClick={()=>dialog.current.close()}>Свернуть · Esc</button>
      </div>
      {open && children}
    </dialog>
  </>;
}

function Pane({ model, task, index, select, info, tab, setTab, comparing, onClose, inspector, secondary=false }) {
  const [details,error] = useFile(task.open ? 'runs/' + model.slug + '/' + task.id : null);
  const [focus,setFocus] = React.useState(null);
  const pane = React.useRef(null);
  const [object,setObject]=React.useState(null);
  const [expanded,expand]=React.useState(false);
  const narrow=useMediaQuery('(max-width: 1099px)');
  const split=inspector && !inspector.hideContext && !comparing && !narrow;
  const target=object?.index===index ? object.name : null;
  const config=info?.config;
  function showObject(name) {
    setObject({name,index});
    if (!split) setTab('Метаданные');
    else expand(false);
  }
  React.useEffect(() => {
    if (focus?.index === index) pane.current?.querySelector('.code-focus-line')?.scrollIntoView({block:'center'});
  },[focus]);
  const r = task.runs[index], d = details?.[index];
  const meta = d?.meta;
  const spread = delta(task);
  const profiles = Object.values(d?.profiles ?? {}).filter(p => p.sizes?.length > 1 && p.sizes.length === p.counts?.length);
  const selector = extra => <div className="md-runbar">
    {task.runs.length > 1 ? task.runs.map((x,i) => <button key={i} aria-pressed={i===index} onClick={() => select(i)}>
      Попытка {i+1} · Q {x.scores.Q?.toFixed(2) ?? '—'}</button>) : <b>Одна попытка · Q {r.scores.Q?.toFixed(2) ?? '—'}</b>}
    {spread != null && <small>ΔQ {spread.toFixed(2)}</small>}
    {extra}
  </div>;
  if (!d) return <p>{error ? 'Не удалось загрузить попытку.' : 'Загружаем попытку…'}</p>;
  const tests = d.tests;
  const issues = [
    ...(tests.compile_errors ?? []).map((message,i) => ({message,line:tests.compile_error_lines?.[i]})),
    ...d.errors,
  ];
  const lines = [...new Set(issues.map(e=>e.line).filter(Boolean))];
  const noCode = r.scores.Q == null;
  const measured = [...'SMOP'].map(axis => r.scores[axis]).filter(v => v != null);
  const view = {
    taskId:task.id, taskName:task.name, category:'B', scores:r.scores,
    diag:{outcome:d.outcome,tests:tests.total ? tests : {}}, breakdown:breakdown(r.scores,d),
    meta:{ generatedAt:meta.generated_at,maxTokens:meta.max_tokens,temperature:meta.temperature,
      reasoningEffort:meta.reasoning_effort,tokensReasoning:meta.tokens_reasoning,finishReason:meta.finish_reason,
      costLabel:(r.cost_source==='estimate'?'≈ ':'')+price(r.context_cost+r.cost_total),time:r.context_elapsed_time+r.elapsed_time,
      tokens:r.context_tokens_input+r.context_tokens_output+r.tokens_input+r.tokens_output,
      tokensOut:r.context_tokens_output+r.tokens_output,calls:r.calls,objects:r.objects },
  };
  const labels = [
    ['Код модели', null],
    ['Условие', null],
    ['Тесты', tests.total ? tests.passed+'/'+tests.total : '—'],
    ['Нагрузка', profiles.length || '—'],
    ['База 1С', r.objects],
    ['Трасса', r.calls],
  ];
  const tabs = <div className="md-tabs" role="group" aria-label="Материалы попытки">
    {labels.map(([label,count]) => <CodeTab key={label} active={tab === label} onClick={() => setTab(label)}
      label={<>{label}{count != null && <span>{count}</span>}</>} />)}
  </div>;
  const code=noCode
    ? <p>{outcomes[d.outcome]}. Решение не получено. Вклад испытания в Q задачи равен нулю.</p>
    : <CodeView key={index} html={d.codeHtml} errorLines={lines} focus={focus?.index===index ? focus : null}/>;
  const prompt=<p className="md-prompt">{info?.signature && <><code>{info.signature}</code>{!inspector && '\n\n'}</>}{(inspector ? info?.prompt?.replace(/([^\n])\n(?=[^\n])/g,'$1 ') : info?.prompt) || 'Условие недоступно'}</p>;
  const tree=config ? <>
    {!inspector && <div className="md-config-note">
      <div className="prism-eyebrow">Метаданные конфигурации</div>
      <p>{d.loaded.length ? 'Модель загрузила в контекст ' + d.loaded.length + ' из ' +
        Object.values(config).reduce((n,group) => n + Object.keys(group).length,0) +
        ' объектов. Они отмечены и раскрыты в дереве.' : 'Модель не загрузила ни одной структуры объекта.'}</p>
    </div>}
    {inspector && <div className="ix-tree-filter">
      <FilterDropdown grow ariaLabel="Объекты в контексте" value={target ?? ''}
        onChange={name=>setObject({index,name:name || null})}
        options={[{key:'',label:'Вся конфигурация · в контексте '+d.loaded.length},
          ...d.loaded.map(name=>({key:name,label:name}))]}/>
    </div>}
    <ConfigView key={index+':'+target} config={config} loaded={d.loaded} only={target}/>
  </> : <p>{info?'Метаданные конфигурации недоступны.':'Загружаем метаданные…'}</p>;
  const issuesPanel=<div className="md-problems">
        <b>{noCode ? outcomes[d.outcome] + ' · вклад в Q равен 0' : r.accepted ? 'Принято' : 'Не принято'}</b>
        {!noCode && <small> · Q = ({measured.join(' + ')}) / {measured.length} = {r.scores.Q.toFixed(2)}</small>}
        {issues.length > 0 && <details key={index} open={issues.length <= 2}>
          <summary>Диагностика 1С · {issues.length}</summary>
          {issues.map(({message,line,tests},i) => <div key={i}>
            {line && <button onClick={()=>{if(!inspector)setTab('Код модели');setFocus({index,line});}}>Строка {line} ↗</button>}
            {' '}{message}{tests && <small> · тесты {tests.join(', ')}</small>}
          </div>)}
        </details>}
      </div>;
  const trace=<Trace key={index} detail={d} run={r} onObject={inspector ? showObject : null}/>;
  const usage=<><Usage runs={[r]}/>{!inspector && <GenParams meta={view.meta}/>}</>;
  const content = <div key={index+tab} className="md-content">
    {tab==='Код модели' && code}
    {tab==='Трасса' && <>{!inspector && usage}{trace}</>}
    {tab==='Расходы' && usage}
    {tab==='Оценка' && <>
      <ErrorTrace errors={issues} goToLine={line=>setFocus({index,line})}/>
      {noCode ? <p>{outcomes[d.outcome]}. Вклад в балл задачи равен нулю.</p> :
        <ScoreBreakdown items={view.breakdown.map(item=>{
          if (item.ax==='S' && tests.compile_errors?.length) return {...item,metric:'Ошибка компиляции'};
          if (item.ax==='M' && d.errors.length) return {...item,metric:item.metric.split(' · ')[0]};
          return item;
        })}/>}
    </>}
    {(tab==='База 1С' || tab==='Метаданные') && tree}
    {tab==='Условие' && prompt}
    {tab==='Тесты' && <TestResults d={d} r={r}/>}
    {tab==='Нагрузка' && <Load profiles={d.profiles}/>}
  </div>;
  if (inspector) {
    const passed=r.scores.M===10;
    const reasons=[];
    if (passed && !r.accepted) {
      if (r.scores.O!=null && r.scores.O<6) reasons.push('O = '+r.scores.O+' при минимуме 6');
      if (r.scores.P!==10) reasons.push('P = '+(r.scores.P ?? '—')+' при требовании 10');
    }
    const dock=[['Трасса',r.calls],['Оценка',issues.length || null],labels[2],labels[3],['Расходы',null]];
    if (!split || ['Условие','Метаданные'].includes(tab)) dock.push(['Условие',null],['Метаданные',d.loaded.length]);
    return <section ref={pane} className={'ix-pane'+(split?' split':'')+(expanded?' code-only':'')}>
      <div className="ix-center">
        <div className="ix-editor">
          {comparing && <PaneHead name={model.name} vendor={model.vendor} onClose={onClose}/>}
          <div className="ix-title">
            <div><Tag color="p">{task.id}</Tag><h2 title={task.name}>{task.name}</h2></div>
            <ScoreVector scores={r.scores} precision={2} style={{gap:12}}/>
          </div>
          <div className="md-runbar">
            <Segmented compact value={index} onChange={select}
              items={task.runs.map((_,i)=>({key:i,label:'Попытка '+(i+1)}))}/>
            <button className="md-expand" onClick={()=>expand(!expanded)}>{expanded?'Все панели':'Только код'}</button>
          </div>
          <div className="ix-status">
            <b className={r.accepted?'pass':r.scores.M===10?'part':'fail'}>{r.accepted?'Принято':passed?'Тесты пройдены':outcomes[d.outcome]}</b>
            {tests.total>0 && <button onClick={()=>{expand(false);setTab('Тесты');}}>Тесты {tests.passed}/{tests.total}</button>}
            {passed && !r.accepted && <button onClick={()=>{expand(false);setTab('Оценка');}}>
              {reasons.join(' · ') || 'Проверить критерии приёмки'}
            </button>}
            <span>{num(view.meta.tokens)} ток.</span><span>{view.meta.time.toFixed(1)} с</span><span>{view.meta.costLabel}</span>
            {issues.length>0 && <button onClick={()=>{expand(false);setTab('Оценка');}}>Диагностика · {issues.length}</button>}
          </div>
          <details className="ix-generation">
            <summary>Параметры генерации · {view.meta.generatedAt?.slice(0,10).split('-').reverse().join('.')} · {view.meta.reasoningEffort ?? 'по умолчанию'}</summary>
            <GenParams meta={view.meta}/>
          </details>
          <div className="ix-code">{code}</div>
        </div>
        {!expanded && <PanelDivider rows name={secondary?'second':'editor'} label="Высота редактора" save={inspector.save}/>}
        {!expanded && <section className="ix-dock">
          <div className="md-tabs" aria-label="Материалы попытки">
            {dock.map(([name,count])=><CodeTab key={name} active={tab===name} onClick={()=>setTab(name)}
              label={<>{name}{count!=null && <span>{count}</span>}</>}/>)}
          </div>
          {content}
        </section>}
      </div>
      {split && !expanded && <PanelDivider name="context" label="Ширина редактора" save={inspector.save}/>}
      {split && !expanded && <div className="ix-context">
        <section><h3>Условие задачи</h3><div className="md-content">{prompt}</div></section>
        <PanelDivider rows name="prompt" label="Высота условия" save={inspector.save}/>
        <section><h3>Метаданные 1С</h3><div key={index+':'+target} className="md-content">{tree}</div></section>
      </div>}
    </section>;
  }
  return <section className="md-pane" ref={pane}>
    {comparing && <PaneHead name={model.name} vendor={model.vendor} onClose={onClose} />}
    <CodePane task={view} selector={selector(
      <FullView title={[model.name,task.id,'Попытка '+(index+1)].join(' · ')}>
        {tabs}{content}
      </FullView>
    )}>
      {issuesPanel}
      {tabs}
      {content}
    </CodePane>
  </section>;
}

export function Attempts({ tasks, model, models, task, run, choose, filterKey, tab, setTab, inspector }) {
  const mobile = useMediaQuery('(max-width: 850px)');
  const [localOther,setLocalOther] = React.useState('');
  const hidden=!mobile && inspector?.hideTasks;
  const other=inspector?.other ?? localOther;
  const setOther=inspector?.compare ?? setLocalOther;
  const [second,setSecond] = React.useState(null);
  const [specs] = useFile('tasks_11');
  const [comparison,error] = useFile(other && other !== model.slug ? 'models/' + other : null);
  const selected = tasks.find(t => t.id === task);
  const compare = other === model.slug ? model : models.find(m => m.slug === other);
  const paired = compare === model ? selected : comparison?.find(t => t.id === task);
  const alt = second?.task === task && second.model === other ? second.index : null;
  const secondIndex = compare === model ? (run+1)%selected.runs.length : inspector?.second ?? alt ?? 0;
  const filter = Object.hasOwn(filters,filterKey) && matchIndex(selected,filterKey)>=0 ? filterKey : 'all';
  const shown = filteredTasks(tasks,filter);
  const picker = React.useRef(null);
  React.useEffect(() => {
    const el = picker.current?.querySelector('[aria-pressed=true]');
    if (!el) return;
    const container = picker.current;
    const bounds = container.getBoundingClientRect();
    const item = el.getBoundingClientRect();
    if (item.top < bounds.top || item.bottom > bounds.bottom)
      container.scrollTop += item.top - bounds.top;
    if (item.left < bounds.left || item.right > bounds.right)
      container.scrollLeft += item.left - bounds.left;
  }, [task,other,filter,inspector?.closed,hidden,mobile]);
  const items = shown.map(t => ({
    taskId:t.id, taskName:t.name, scores:t.stats, category:'B',
    marks:<span className="md-marks">{t.runs.map((r,i) =>
      <i key={i} title={'Попытка '+(i+1)+' · Q '+(r.scores.Q?.toFixed(2) ?? '—')}
        className={r.scores.M===10 ? 'pass' : r.scores.M>0 ? 'part':'fail'} />)}</span>,
  }));
  function selectTask(id) {
    if (compare === model && tasks.find(t => t.id === id)?.runs.length < 2) setOther('');
    setSecond(null);
    choose(id,matchIndex(tasks.find(t=>t.id===id),filter),filter);
  }
  const common = {inspector,comparing:!!other,info:specs?.[task],tab,setTab};
  const closed=inspector?.closed;
  const slots=Array.from({length:inspector && filter==='all' ? model.closed : 0},(_,i)=>({
    taskId:'H'+(i+1),taskName:'Закрытая задача',category:'H',scores:{},marks:<span style={{width:16}}/>,slot:i+1,
  }));
  const current=closed ? slots[closed-1] : items.find(t=>t.taskId===task);
  const groups=[['B','Открытые задачи'],['H','Закрытые задачи']];
  function changeFilter(next) {
    const list=filteredTasks(tasks,next);
    const first=next!=='spread' && list.includes(selected) ? selected : list[0];
    if (!first) return;
    setSecond(null);
    choose(first.id,first===selected && !Object.hasOwn(outcomes,next) ? run : matchIndex(first,next),next);
  }
  return <>
    <div className="md-controls">
      <FilterDropdown grow ariaLabel="Фильтр задач" value={filter} onChange={changeFilter}
        options={Object.entries(filters).map(([key,label])=>({key,label,disabled:!tasks.some(t=>matchIndex(t,key)>=0)}))}/>
      <FilterDropdown grow ariaLabel="Сравнить с" value={other} onChange={v=>{setOther(v);setSecond(null);}}
        options={[{key:'',label:'Без сравнения'},
          ...(!closed && selected.runs.length>1 ? [{key:model.slug,label:'Другая попытка'}] : []),
          ...models.filter(m=>m.slug!==model.slug).map(m=>({key:m.slug,label:m.name}))]}/>
    </div>
    <div className={'md-work' + (other ? ' comparing' : '')+(hidden?' without-tasks':'')}>
      {mobile ?
        <MobileTaskPicker gen={{tasks:[...items,...slots]}} groups={groups}
          sel={current?.taskId} setSel={id=>id.startsWith('H') ? inspector.showClosed(Number(id.slice(1))) : selectTask(id)} current={current} />
        : !hidden && <aside ref={picker} className="md-box">
          <div className="prism-eyebrow">Открытые задачи · {shown.length}</div>
          {items.map(t => <TaskItem key={t.taskId} active={!closed && task===t.taskId} onClick={() => selectTask(t.taskId)}
            t={{...t, taskId:t.taskId.replace('P1-1-','')}} marks={t.marks}/>)}
          {!!slots.length && <div className="prism-eyebrow">Закрытые задачи · {slots.length}</div>}
          {slots.map(t=><TaskItem key={t.taskId} active={closed===t.slot} t={t} marks={t.marks}
            onClick={()=>inspector.showClosed(t.slot)}/>)}
        </aside>}
      {inspector && !mobile && !hidden && <PanelDivider name="tasks" label="Ширина списка задач" save={inspector.save}/>}
      <div className="md-comparison">
        <div className={closed ? "md-pair closed" : "md-pair"}>
          {closed ? [model,compare].filter(Boolean).map(m=>
            <section key={m.id} className="md-box">
              <PaneHead name={m.name} vendor={m.vendor} onClose={m!==model ? ()=>setOther('') : undefined}/>
              <div className="md-line">
                <h3>За все закрытые задачи · {m.closed}</h3>
                <Tag color="p">Q {m.closedScore?.toFixed(2) ?? '—'}</Tag>
              </div>
              <p>Индивидуальные оценки и условия закрытых задач не публикуются.</p>
            </section>) : <>
          <Pane key={task} model={model} task={selected} index={run} select={i => choose(task,i)} {...common} />
          {inspector && other && !closed && <PanelDivider name="compare" label="Ширина сравниваемых решений" save={inspector.save}/>}
          {other && (compare === model && selected.runs.length < 2 ? <p>Для этой задачи нет второй попытки.</p> :
            paired ? <Pane secondary key={other+task} model={compare} task={paired} index={secondIndex} {...common} onClose={()=>setOther('')}
              select={i => {if (compare === model && i===run) choose(task,secondIndex);if(compare!==model && inspector) inspector.setSecond(i);else setSecond({task,model:other,index:i});}} />
              : <p>{error || comparison ? 'Для этой задачи сравнение недоступно.' : 'Загружаем сравнение…'}</p>)}
          </>}
        </div>
      </div>
    </div>
  </>;
}
