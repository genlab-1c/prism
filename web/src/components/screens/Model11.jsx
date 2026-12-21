import { CodeTab } from '../prism/ModelPanels.jsx';
import { ModelReport, sections } from '../prism/ModelReport.jsx';
import React from 'react';
import { Attempts, useFile } from '../prism/Attempts.jsx';
import { ModelDetailLayout } from '../prism/ModelLayout.jsx';
import { ModelSummary } from '../prism/ModelSummary.jsx';
import '../../styles/model11.css';

export default function Model11({model, models}) {
  const [tasks,error] = useFile('models/' + model.slug);
  const [tab,setTab] = React.useState('Код модели');
  const [position,setPosition] = React.useState({});
  React.useEffect(() => {
    const sync = () => {
      const q = new URLSearchParams(location.search);
      setPosition({section:q.has('task') ? 'solutions' : q.get('section'),id:q.get('task'), filter:q.get('filter') || 'all',index:q.get('run') === '2' ? 1 : 0});
    };
    sync();
    window.addEventListener('popstate',sync);
    return () => window.removeEventListener('popstate',sync);
  },[]);
  const selected = tasks?.find(t => t.id === position.id) ?? tasks?.[0];
  const current = !model.report ? 'solutions' : Object.hasOwn(sections,position.section) ? position.section : 'overview';
  function switchSection(section) {
    const url = new URL(location.href);
    url.searchParams.delete('task');
    url.searchParams.delete('run');
    url.searchParams.delete('filter');
    if (section === 'overview') url.searchParams.delete('section');
    else url.searchParams.set('section',section);
    history.pushState(null,'',url);
    setPosition({section});
  }
  function choose(id,index=0,filter=position.filter ?? 'all') {
    const url = new URL(location.href);
    url.searchParams.delete('section');
    if (filter==='all') url.searchParams.delete('filter');
    else url.searchParams.set('filter',filter);
    url.searchParams.set('task',id);
    url.searchParams.set('run',index+1);
    history.pushState(null,'',url);
    if (current !== 'solutions') {
      setTab('Код модели');
      requestAnimationFrame(()=>document.querySelector('.md-browser')?.scrollIntoView());
    }
    setPosition({section:'solutions',id,index,filter});
  }
  function navigate(view,id) {
    location.assign(import.meta.env.BASE_URL + (view==='leaderboard' ? '?bank=1.1' : 'm/1.1/'+id+'/'));
  }
  return <ModelDetailLayout className="md11" model={model} ranked={models}
    idx={models.findIndex(m=>m.id===model.id)} navigate={navigate} sharePath={'m/1.1/'+model.id+'/'}
    summary={<ModelSummary model={model} models={models} total={model.rankedCount ?? models.length}/>}>
    {model.report && <nav className="md-tabs" aria-label="Разделы карточки">
      {Object.entries(sections).map(([key,label]) =>
        <CodeTab key={key} label={label} active={current===key} onClick={()=>switchSection(key)}/>)}
    </nav>}
    {current !== 'solutions' ? <ModelReport section={current} model={model} tasks={tasks} choose={choose} error={error}/> :
    <section className="md-browser">
      <h2>Разбор решений</h2>
      {selected ? <>
        <p>Всего задач в рейтинге — {model.attempts/2}. Открытых — {tasks.length}. Для каждой доступны две попытки.</p>
        <Attempts tasks={tasks} model={model} models={models} task={selected.id} run={position.index ?? 0}
          choose={choose} filterKey={position.filter} tab={tab} setTab={setTab}/>
      </> : <p>{error ? 'Не удалось загрузить список решений.' : 'Загружаем решения…'}</p>}
    </section>}
  </ModelDetailLayout>;
}
