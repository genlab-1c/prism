import React from 'react';
import { BankSwitch } from '../prism/BankSwitch.jsx';
import { useFile } from '../prism/Attempts.jsx';
import { ConfigView } from '../prism/ConfigView.jsx';
import '../../styles/tasks11.css';

const names = {'документ-движения':'движения документа','план-видов-характеристик':'план видов характеристик','регистр-сведений':'регистр сведений','регистр-накопления':'регистр накопления'};
const label = key => names[key] || key.replaceAll('-',' ');
const reset = {task:null,model:null,run:null,tab:null,panel:null,compare:null,second:null};
function useRoute() {
  const [query,set]=React.useState(location.search);
  React.useEffect(()=>{
    const sync=()=>set(location.search);
    window.addEventListener('popstate',sync);
    return ()=>window.removeEventListener('popstate',sync);
  },[]);
  const go=(changes,replace=false)=>{
    const url=new URL(location.href);
    for(const [k,v] of Object.entries(changes)){
      if(v==null||v==='') url.searchParams.delete(k);
      else url.searchParams.set(k,v);
    }
    if(url.search===location.search) return;
    history[replace?'replaceState':'pushState'](null,'',url);
    set(url.search);
    if('task' in changes) window.scrollTo(0,0);
  };
  return [Object.fromEntries(new URLSearchParams(query)),go];
}
function TaskName({row,go,compact}) {
  return <button className="t-name" onClick={e=>{e.stopPropagation();go({...reset,task:row.id});}}>
    <span>{row.id}</span><strong>{row.name}</strong>
    {!compact&&<small>{row.tags.slice(0,3).map(label).join(' · ')}</small>}
  </button>;
}

function TaskCard({row, go}) {
  const [copied, setCopied] = React.useState('');
  async function copyLink() {
    try {
      await navigator.clipboard.writeText(location.href);
      setCopied('Ссылка скопирована');
    } catch {
      setCopied('Скопируйте адрес страницы');
    }
  }
  return <article className="collection t-card-detail">
    <div className="t-options">
      <button onClick={() => go(reset)}>← Каталог</button>
      <button onClick={copyLink}>{copied || 'Скопировать ссылку'}</button>
    </div>
    <p>PRISM-1.1 · {row.id}</p>
    <h1>{row.name}</h1>
    <div className="t-tags">{row.tags.map(tag => <span key={tag}>{label(tag)}</span>)}</div>
    <p className="t-prompt">{row.prompt}</p>
    {row.signature && <pre>{row.signature}</pre>}
    {row.authors?.map(a => <p key={a.name}>Автор · {a.github ? <a href={a.github}>{a.name} ↗</a> : a.name}</p>)}
    {row.config && <details><summary>Конфигурация 1С</summary><ConfigView config={row.config}/></details>}
  </article>;
}

export default function Tasks11({releases,selectBank}) {
  const [specs,error] = useFile('tasks_11');
  const [state,go] = useRoute();
  const rows = React.useMemo(() => Object.entries(specs || {}).map(([id,t]) => ({
    ...t, id, tags:[...new Set([...(t.tags.platform || []), ...(t.tags.skill || [])])],
  })), [specs]);
  const tags = [...new Set(rows.flatMap(r => r.tags))].sort((a,b) => a.localeCompare(b,'ru'));
  const selected = rows.find(t => t.id === state.task);
  const byTests = state.sort === 'tests';
  const visible = rows.filter(t => (!state.tag || t.tags.includes(state.tag)) &&
      [t.id,t.name,...t.tags.map(label)].join(' ').toLowerCase().includes((state.q || '').trim().toLowerCase()))
    .sort((a,b) => (state.dir === 'desc' ? -1 : 1) *
      (byTests ? (a.testsCount ?? 0) - (b.testsCount ?? 0) : a.id.localeCompare(b.id)));
  const release = releases.find(r => r.version === '1.1');
  return <main className="t11">
    <BankSwitch releases={releases} active select={selectBank}/>
    {error ? <p>Не удалось загрузить каталог.</p> : !specs ? <p>Загрузка…</p> :
      selected ? <TaskCard key={selected.id} row={selected} go={go}/> : <>
        <h1>Открытые задачи PRISM-1.1</h1>
        <p>В каталоге {release.open} задач. Ещё {release.closed} входят в закрытую часть банка.</p>
        <div className="t-filter">
          <input aria-label="Поиск задачи" type="search" placeholder="Поиск по названию или ID…" value={state.q || ''} onChange={e => go({q:e.target.value},true)}/>
          <select aria-label="Механизм" value={state.tag || ''} onChange={e => go({tag:e.target.value})}>
            <option value="">Все механизмы</option>
            {tags.map(k => <option key={k} value={k}>{label(k)}</option>)}
          </select>
          {(state.tag || state.q) && <button onClick={() => go({q:null,tag:null})}>Сбросить</button>}
          <span>Задач {visible.length} из {rows.length}</span>
        </div>
        {!visible.length ? <p>Нет задач с такими параметрами.</p> :
          <div className="t-scroll"><table className="t-list catalog">
            <thead><tr>{[['id','Задача'],['tests','Тесты']].map(([key,title]) => {
              const active = (byTests ? 'tests' : 'id') === key;
              const desc = state.dir === 'desc';
              return <th key={key} aria-sort={active ? desc ? 'descending' : 'ascending' : 'none'}>
                <button onClick={() => go({sort:key,dir:active && !desc ? 'desc' : 'asc'})}>
                  {title} {active ? desc ? '↓' : '↑' : '↕'}
                </button>
              </th>;
            })}<th/></tr></thead>
            <tbody>{visible.map(row => <tr key={row.id} onClick={() => go({...reset, task:row.id})}>
              <td><TaskName row={row} go={go}/></td><td>{row.testsCount ?? '—'}</td><td>→</td>
            </tr>)}</tbody>
          </table></div>}
      </>}
  </main>;
}
