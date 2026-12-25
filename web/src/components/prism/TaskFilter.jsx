import React from 'react';
import { FilterDropdown } from '../chrome/FilterDropdown.jsx';
import descriptions from '../../data/task-descriptions.json';

const names = {'документ-движения':'движения документа','план-видов-характеристик':'план видов характеристик','регистр-сведений':'регистр сведений','регистр-накопления':'регистр накопления'};
const label = key => names[key] || key.replaceAll('-',' ');

export function catalog(specs,state,go,tagLabels={}) {
  const rows=Object.entries(specs || {}).map(([id,t])=>({
    ...t,id,description:descriptions[id],
    topics:[...new Set([...(t.tags?.platform || []), ...(t.tags?.skill || [])])],
  }));
  const tags=[...new Set(rows.flatMap(r=>r.topics))];
  const labels=Object.fromEntries(tags.map(k=>[k,tagLabels[k] || label(k)]));
  tags.sort((a,b)=>labels[a].localeCompare(labels[b],'ru'));
  const query=(state.q || '').trim().toLowerCase();
  const visible=rows.filter(t=>(!state.tag || t.topics.includes(state.tag)) &&
      [t.id,t.name,t.description,...t.topics,...t.topics.map(k=>labels[k]),...(t.authors || []).map(a=>a.name)]
        .join(' ').toLowerCase().includes(query))
    .sort((a,b)=>(state.dir==='desc' ? -1 : 1) *
      ((state.sort==='tests' ? a.testsCount-b.testsCount : 0) || a.id.localeCompare(b.id,'en',{numeric:true})));
  return {visible,labels,filter:{tags,labels,count:visible.length,total:rows.length,state,go}};
}

export function TaskFilter({tags,labels,count,total,state,go}) {
  return <>
      <div className="t-filter">
        <input aria-label="Поиск задачи" type="search" placeholder="Название, описание, ID или автор" value={state.q || ''}
          onChange={e => go({q:e.target.value,task:null},true)}/>
        <FilterDropdown grow ariaLabel="Тема" value={state.tag || ''} onChange={tag=>go({tag,task:null})}
          options={[{key:'',label:'Все темы'},...tags.map(k=>({key:k,label:labels[k]}))]}/>
        <FilterDropdown grow ariaLabel="Сортировка" value={(state.sort || 'id')+'-'+(state.dir || 'asc')}
          onChange={key=>{const [sort,dir]=key.split('-');go({sort,dir});}}
          options={[{key:'id-asc',label:'По номеру ↑'},{key:'id-desc',label:'По номеру ↓'},
            {key:'tests-asc',label:'По числу тестов ↑'},{key:'tests-desc',label:'По числу тестов ↓'}]}/>
        <span>{count} из {total}</span>
        {(state.tag || state.q) && <button onClick={() => go({q:null,tag:null})}>Сбросить</button>}
      </div>
      {!count && <p>Нет задач с такими параметрами.</p>}
  </>;
}
