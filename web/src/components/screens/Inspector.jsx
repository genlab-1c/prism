import React from 'react';
import { usePanelLayout } from '../prism/PanelDivider.jsx';
import { FilterDropdown } from '../chrome/FilterDropdown.jsx';
import { Attempts, useFile } from '../prism/Attempts.jsx';
import { VendorLogo } from '../prism/VendorLogo.jsx';
import { Button } from '../core/Button.jsx';
import { Icon } from '../chrome/Chrome.jsx';
import '../../styles/model11.css';
import '../../styles/inspector.css';

const panels = {trace:'Трасса',score:'Оценка',tests:'Тесты',load:'Нагрузка',usage:'Расходы',prompt:'Условие',config:'Метаданные'};
function readState() {
  const params=new URLSearchParams(location.search);
  return Object.fromEntries(params);
}

export default function Inspector({models}) {
  const layout=usePanelLayout();
  const [hideTasks,setHideTasks]=React.useState(false);
  const [hideContext,setHideContext]=React.useState(false);
  const [state,setState]=React.useState(null);
  const [full,setFull]=React.useState(false);
  const [copied,setCopied]=React.useState(false);
  React.useEffect(()=>{
    const sync=()=>setState(readState());
    const escape=e=>{if(e.key==='Escape')setFull(false);};
    sync();
    window.addEventListener('popstate',sync);
    window.addEventListener('keydown',escape);
    return ()=>{window.removeEventListener('popstate',sync);window.removeEventListener('keydown',escape);};
  },[]);
  const model=models.find(m=>m.id===state?.model) ?? models[0];
  const [tasks,error]=useFile(state && model && 'models/'+model.slug);
  const selected=tasks?.find(t=>t.id===state?.task) ?? tasks?.[0];
  const run=state?.run==='2'?1:0;
  // Номер обозначает позицию заглушки в интерфейсе, без связи с ID задач.
  const slot=Number(state?.closed);
  const closed=Number.isInteger(slot) && slot>0 && slot<=model?.closed ? slot : null;
  const panel=Object.hasOwn(panels,state?.panel)?state.panel:'trace';
  const other=models.find(m=>m.id===state?.compare && (!closed || m!==model));
  function update(patch,replace=false) {
    const url=new URL(location.href);
    const values={model:model.id,task:closed?null:selected?.id,run:closed?null:run+1,...patch};
    for (const [k,v] of Object.entries(values)) {
      if(v==null || v==='') url.searchParams.delete(k);
      else url.searchParams.set(k,v);
    }
    history[replace?'replaceState':'pushState'](null,'',url);
    setState(readState());
    setCopied(false);
  }
  async function copy() {
    update({},true);
    try {
      await navigator.clipboard.writeText(location.href);
      setCopied(true);
      setTimeout(()=>setCopied(false),1600);
    } catch {window.prompt('Ссылка на решение',location.href);}
  }
  function choose(task,i,filter=state.filter ?? 'all') {
    update({task,closed:null,run:i+1,filter:filter==='all'?null:filter,second:task!==selected?.id?null:state.second});
  }
  const inspector={
    save:layout.save,hideTasks,hideContext,
    closed,showClosed:n=>update({closed:n,task:null,run:null,filter:null,second:null,compare:other===model?null:other?.id}),
    other:other?.slug ?? '',second:state?.second==='2'?1:0,
    compare:slug=>update({compare:models.find(m=>m.slug===slug)?.id,second:null}),
    setSecond:i=>update({second:i+1}),
  };
  return <main style={layout.style} className={'md11 inspector'+(full?' is-full':'')}>
    <div className="ix-bar">
      {model && <div className="ix-model">
        <VendorLogo vendor={model.vendor} name={model.name} size={30}/>
        <FilterDropdown grow ariaLabel="Модель" value={model.id}
          onChange={id=>update({model:id,compare:null,second:null,filter:null})}
          options={models.map(m=>({key:m.id,label:m.name}))}/>
      </div>}
      {model && <div className="ix-passport">
        <span>Только PRISM-1.1</span>
        <span>{model.family} · {model.provider} → {model.inference}</span>
        <span>Рассуждения <b>{model.effort || '—'}</b></span>
        <span>Квантование <b>{model.quantization || 'нет данных'}</b></span>
        <span>Температура <b>{model.temperature ?? '—'}</b></span>
        <span>Лимит <b>{model.limit?.toLocaleString('ru-RU')} ток.</b></span>
        {model.date && <span>Прогон <b>{model.date.slice(0,10).split('-').reverse().join('.')}</b></span>}
        <div className="ix-layout">
          <button aria-pressed={!hideTasks} onClick={()=>setHideTasks(v=>!v)}>Задачи</button>
          {!other && !closed && <button className="ix-context-toggle" aria-pressed={!hideContext}
            onClick={()=>setHideContext(v=>!v)}>Контекст</button>}
          <button onClick={()=>{layout.save();setHideTasks(false);setHideContext(false);}}>Сбросить размеры</button>
        </div>
      </div>}
      <div className="ix-actions">
        <Button size="sm" variant="ghost" disabled={!selected} onClick={copy} iconLeft={<Icon name={copied?'check':'share'} size={14}/>}>{copied?'Скопировано':'Поделиться'}</Button>
        <Button size="sm" variant="secondary" onClick={()=>setFull(v=>!v)}>{full?'Свернуть · Esc':'Развернуть'}</Button>
      </div>
    </div>
    {!model ? <p>Пока нет опубликованных решений PRISM-1.1.</p> :
      selected ? <Attempts key={model.id} inspector={inspector} tasks={tasks} model={model} models={models}
        task={selected.id} run={run} choose={choose} filterKey={state.filter}
        tab={panels[panel]} setTab={name=>update({panel:Object.keys(panels).find(k=>panels[k]===name)},true)}/>
        : <p>{error?'Не удалось загрузить решения. Обновите страницу.':'Загружаем открытые задачи…'}</p>}
  </main>;
}
