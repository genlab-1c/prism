/* PRISM web — страница банка задач из данных (public/data/tasks.json + tasks_meta.json
   + task_matrix.json). Первым экраном — карта прогона (задача × модель): страница
   начинается с результата, как лидерборд, а не с вводного текста.
   Ниже — сам банк: каждая задача раскрывается в условие, сигнатуру, тесты, объекты базы.
   Параметры генерации и системные промпты — внизу, справочным блоком. */
import React from 'react';
import { GenerationPanel } from '../prism/GenerationPanel.jsx';
import { TaskFilter, catalog } from '../prism/TaskFilter.jsx';
import { TaskRow, TaskCatalogHeading } from '../prism/TaskRow.jsx';
import TaskHeatmap from '../prism/TaskHeatmap.jsx';
import BankStats from '../prism/BankStats.jsx';
import { BankSwitch } from '../prism/BankSwitch.jsx';
import leaderboard from '../../data/leaderboard.json';

const Tasks11 = React.lazy(() => import('./Tasks11.jsx'));
const BASE = import.meta.env.BASE_URL;

function useRoute() {
  const [query,set]=React.useState(null);
  React.useEffect(()=>{
    const sync=()=>set(location.search);
    sync();
    window.addEventListener('popstate',sync);
    return ()=>window.removeEventListener('popstate',sync);
  },[]);
  const go=(changes,replace=false)=>{
    const url=new URL(location.href);
    if ('bank' in changes) url.search='';
    for(const [k,v] of Object.entries(changes)){
      if(v==null||v==='') url.searchParams.delete(k);
      else url.searchParams.set(k,v);
    }
    if(url.search===location.search) return;
    history[replace?'replaceState':'pushState'](null,'',url);
    set(url.search);

  };
  return [Object.fromEntries(new URLSearchParams(query ?? '')),go,query!==null];
}

export default function TasksPage({matrix11}) {
  const [info, setInfo] = React.useState(null);
  const [meta, setMeta] = React.useState(null);
  React.useEffect(()=>{
    const controller=new AbortController();
    fetch(BASE+'data/tasks_meta.json',{signal:controller.signal})
      .then(r=>r.ok ? r.json() : Promise.reject())
      .then(setMeta).catch(()=>{if (!controller.signal.aborted) setMeta({});});
    return ()=>controller.abort();
  },[]);
  const [matrix, setMatrix] = React.useState(null);
  const [state,go,ready]=useRoute();
  const next=state.bank==null || ['1.1','prism-1.1-1226'].includes(state.bank);
  const [err, setErr] = React.useState(false);
  const openId=state.task;
  const rowRefs = React.useRef({});

  React.useEffect(() => {
    if (next !== false || info) return;
    let alive = true;
    Promise.all([
      fetch(`${BASE}data/tasks.json`).then((r) => (r.ok ? r.json() : Promise.reject())),
      fetch(`${BASE}data/task_matrix.json`).then((r) => (r.ok ? r.json() : null)).catch(() => null),
    ]).then(([i, x]) => {
      if (alive) { setInfo(i); setMatrix(x); }
    }).catch(() => { if (alive) setErr(true); });
    return () => { alive = false; };
  }, [next, info]);

  const selectBank = value => {
    if (value === next) return;
    go({bank:value?'1.1':'1.0'});
    window.dispatchEvent(new Event('prism-bankchange'));
  };
  function openTask(id) {
    if (id===openId && rowRefs.current[id]) rowRefs.current[id].scrollIntoView({block:'start'});
    else go({task:id,q:null,tag:null});
  }
  React.useEffect(()=>{
    if (!next && openId && info) rowRefs.current[openId]?.scrollIntoView({block:'start'});
  },[next,info,openId]);

  const stats10 = React.useMemo(() => Object.fromEntries((matrix?.tasks || []).map((t) => [t.id, t])), [matrix]);

  const release=leaderboard.meta.bankReleases.find(r=>r.version===(next?'1.1':'1.0'));
  const conditions=meta?.conditions?.[release.id];
  const panel=conditions ? <GenerationPanel info={conditions}/> : meta ? <p>Условия генерации недоступны.</p> : null;
  if (!ready) return <main className="tasks-page">Загрузка…</main>;
  if (next) return <React.Suspense fallback={<main className="tasks-page">Загрузка…</main>}>
    <Tasks11 panel={panel} state={state} go={go} matrix={matrix11} releases={leaderboard.meta.bankReleases} selectBank={selectBank} />
  </React.Suspense>;
  if (err) return <main className="tasks-page"><p style={{ padding: '40px 0', color: 'var(--ink-400)', fontFamily: 'var(--font-mono)' }}>данные задач не найдены.</p></main>;
  if (!info || !meta) return <main className="tasks-page"><p style={{ padding: '40px 0', color: 'var(--ink-400)', fontFamily: 'var(--font-mono)' }}>загрузка…</p></main>;

  const {visible,labels,filter}=catalog(info,state,go,matrix?.tagLabels);
  const groups = [['A', 'Категория A · алгоритмика'], ['B', 'Категория B · платформа 1С']];

  return (
    <main className="tasks-page">
      <BankSwitch releases={leaderboard.meta.bankReleases} active={next} select={selectBank} />
      {matrix && <TaskHeatmap data={matrix} onOpenTask={openTask} />}
      {matrix && <BankStats data={matrix} />}

      <TaskCatalogHeading release={release}/>
      <TaskFilter {...filter}/>
      {groups.map(([cat, label]) => {
        const list = visible.filter((t) => t.category === cat);
        if (!list.length) return null;
        return (
          <section key={cat} style={{ marginBottom: 32 }}>
            <h2 style={{ margin: '0 0 14px', fontSize: 16, fontWeight: 600, color: 'var(--ink-100)' }}>{label}</h2>
            {list.map((t) => (
              <TaskRow key={t.id} t={t} info={info[t.id]} stat={stats10[t.id]} unit="моделей" tagLabels={labels}
                ref={(el) => { rowRefs.current[t.id] = el; }}
                open={openId === t.id}
                onToggle={() => go({task:openId===t.id ? null : t.id})} />
            ))}
          </section>
        );
      })}
      {panel}
    </main>
  );
}
