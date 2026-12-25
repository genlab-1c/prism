import React from 'react';
import { BankSwitch } from '../prism/BankSwitch.jsx';
import { useFile } from '../prism/Attempts.jsx';
import TaskHeatmap from '../prism/TaskHeatmap.jsx';
import { TaskRow, TaskCatalogHeading } from '../prism/TaskRow.jsx';
import { TaskFilter, catalog } from '../prism/TaskFilter.jsx';
import '../../styles/tasks11.css';

const reset = {task:null,model:null,run:null,tab:null,panel:null,compare:null,second:null};
function inspectorLink(task,column) {
  const params=new URLSearchParams({task,model:column.model,run:column.run});
  return import.meta.env.BASE_URL+'inspector/?'+params;
}

export default function Tasks11({releases,selectBank,matrix,state,go,panel}) {
  const [specs,error] = useFile('tasks_11');
  const current=React.useRef(null);
  const {visible,labels,filter}=catalog(specs,state,go);
  const stats=Object.fromEntries(matrix.tasks.map(t=>[t.id,t]));
  const release = releases.find(r => r.version === '1.1');
  function open(id,columnId) {
    const column=matrix.models.find(c=>c.id===columnId);
    if (id.startsWith('H')) {
      const params=new URLSearchParams({closed:id.slice(1)});
      if (column) params.set('model',column.model);
      location.assign(import.meta.env.BASE_URL+'inspector/?'+params);
    }
    else if (column) location.assign(inspectorLink(id,column));
    else if (state.task===id && current.current) current.current.scrollIntoView({block:'start'});
    else go({...reset,task:id,q:null,tag:null});
  }
  React.useEffect(()=>{
    if (state.task && specs) current.current?.scrollIntoView({block:'start'});
  },[state.task,specs]);
  return <main className="tasks-page t11">
    <BankSwitch releases={releases} active select={selectBank}/>
    {matrix.tasks.length ? <TaskHeatmap data={matrix} closedCount={release.closed} onOpenTask={open}/> :
      <section className="bank-stats"><div className="bank-stats-head"><h2>Карта прогона</h2><p>Пока нет данных.</p></div></section>}
    <section className="bank-stats"><div className="bank-stats-head">
      <h2>Статистика по банку задач</h2>
      <p>Пока нет данных для статистики по банку.</p>
    </div></section>
    <TaskCatalogHeading release={release}/>
    {error ? <p>Не удалось загрузить каталог.</p> : !specs ? <p>Загрузка…</p> : <>
      <TaskFilter {...filter}/>
      {visible.map(t=><TaskRow key={t.id} t={t} info={t} stat={stats[t.id]} tagLabels={labels}
        ref={state.task===t.id ? current : null} unit="попыток" open={state.task===t.id}
        onToggle={()=>go({...reset,task:state.task===t.id?null:t.id})}>
        {matrix.models.length>0 && <div className="task-links">
          <span>В инспекторе</span>
          {matrix.models.filter(m=>m.run===1).map(m=>
            <a key={m.id} href={inspectorLink(t.id,m)}>{m.name}</a>)}
        </div>}
      </TaskRow>)}
    </>}
    {panel}
  </main>;
}
