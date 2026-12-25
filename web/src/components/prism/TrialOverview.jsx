import React from 'react';
import { ProfileGrid, Segmented } from '../leaderboard/ProfileGrid.jsx';
import { trialOutcomes, funnelFor, frequentProblems } from '../../lib/trialMap.js';
import { SkillPanel, FunnelPanel } from './ModelPanels.jsx';
import { outcomes } from '../../lib/attemptFilters.js';
import { mean, num } from './Attempts.jsx';

const percent = n=>n.toLocaleString('ru-RU',{style:'percent',maximumFractionDigits:1});
const labels = {
  'документ-движения':'движения документа', 'регистр-сведений':'регистр сведений',
  'регистр-накопления':'регистр накопления', 'срез-последних':'срез последних',
  'табличная-часть':'табличная часть', 'виртуальная-таблица':'виртуальная таблица',
};

// Каждая задача имеет одинаковый вес независимо от числа измеренных попыток.
function profileFor(tasks,field,axis) {
  const profile=Object.create(null);
  for (const tag of new Set(tasks.flatMap(t=>t[field] ?? []))) {
    const group=tasks.filter(t=>t[field]?.includes(tag));
    if (group.length<2) continue;
    const values=group.flatMap(t=>{
      const scores=t.runs.map(r=>r.scores[axis]).filter(Number.isFinite);
      return scores.length ? [mean(scores)] : [];
    });
    if (values.length) profile[tag]={value:mean(values),n:values.length,total:group.length};
  }
  const cols=Object.keys(profile).sort((a,b)=>profile[b].total-profile[a].total || a.localeCompare(b,'ru'));
  return {profile,cols,labels:Object.fromEntries(cols.map(k=>[k,labels[k] ?? k.replaceAll('-',' ')]))};
}

function diagnostic(run) {
  if (run.accepted) return 'Решение принято.';
  if (run.issue) return run.issue;
  if (run.outcome==='token_limit') return run.reasoning!=null && run.tokens_output
    ? 'На рассуждения ушло '+num(run.reasoning)+' из '+num(run.tokens_output)+' выходных токенов.'
    : 'Лимит ответа исчерпан без решения.';
  if (run.outcome==='solved') {
    const {P,O}=run.scores;
    if (P!=null && P<10) return 'Платформа P = '+P+' при требовании 10.';
    if (O!=null && O<6) return 'Оптимальность O = '+O+' при минимуме 6.';
    return 'Функциональные тесты пройдены. Подробности приёмки — в разборе оценки.';
  }
  if (run.checks) return 'Пройдено проверок — '+run.checks.join(' из ')+'.';
  return outcomes[run.outcome];
}

const modes=['Q','S','M','O','P','Исход'].map(key=>({key,label:key}));
const shortOutcome={solved:'Решено',compile:'Компил.',runtime:'Сбой',wrong:'Неверно',token_limit:'Лимит',refused:'Отказ'};

export function TrialOverview({model,tasks,choose}) {
  const [mode,setMode]=React.useState('Q');
  const byId=new Map(tasks.map(t=>[t.id,t]));
  const taskLabels=Object.fromEntries(tasks.map(t=>[t.id,t.id.split('-').pop()]));
  const {outcomes:counts,tests}=model.report;
  const skills=profileFor(tasks,'skill','M');
  const platform=profileFor(tasks,'platform','P');
  const problems=frequentProblems(tasks,diagnostic);
  return <>
    <section id="skills">
      <h2>Профиль навыков</h2>
      <p>Показаны навыки, встречающиеся хотя бы в двух открытых задачах. Рядом с баллом — число задач с измерением из общего числа задач по этому навыку.</p>
      <div className="md-pair">
        <SkillPanel title="Работа с данными" sub="M · соответствие условию задачи" axis="A" {...skills}/>
        <SkillPanel title="Механизмы 1С" sub="P · работа с платформой и метаданными" axis="B" {...platform}/>
      </div>
      {!skills.cols.length && !platform.cols.length && <p>Недостаточно измерений для профиля.</p>}
    </section>
    <section className="md-box">
      <FunnelPanel flat title="Где модель ошибается" sub={model.attempts+' попыток по всему банку'}
        funnel={funnelFor(counts,model.attempts)}/>
    </section>
    <section>
      <div className="md-line">
        <h2>Открытые задачи · {tasks.length}</h2>
        <Segmented compact value={mode} items={modes} onChange={setMode}/>
      </div>
      <p>Столбец — задача. Выберите ячейку, чтобы открыть попытку. {mode!=='Исход' && 'Прочерк означает, что балл не измерен.'}</p>
      <ProfileGrid heading="Попытка" rows={[{id:0},{id:1}]} rowLabel={row=>'№ '+(row.id+1)}
        axis={'SMOP'.includes(mode)?mode.toLowerCase():'p'} cols={tasks.map(t=>t.id)} labels={taskLabels}
        onCell={(row,id)=>choose(id,row.id,'all')} cell={(row,id)=>{
          const task=byId.get(id),run=task.runs[row.id];
          const title=task.name+' · попытка '+(row.id+1);
          const scores=[...'QSMOP'].map(k=>k+' '+(run.scores[k]??'—')).join(' · ');
          const status=outcomes[run.outcome], reason=diagnostic(run);
          return {
            value:run.scores[mode],
            ...(mode==='Исход' && {text:shortOutcome[run.outcome],color:trialOutcomes[run.outcome]?.[1]}),
            ariaLabel:[title,status,scores,reason].join('. '),
            tip:<><b>{title}</b><br/>{status}<br/>{scores}<br/>{reason}</>,
          };
        }}/>
    </section>
    {(problems.length>0 || tests?.total>0) && <section className="md-box">
      {problems.length>0 && <>
        <h3>Частые ошибки на открытых задачах</h3>
        {problems.map(({message,task,index,count})=>
          <div className="md-problems" key={message}>
            <b>×{count}</b> · {message}{' '}
            <button onClick={()=>choose(task,index,'all')} aria-label={'Открыть пример — '+message}>Пример</button>
          </div>)}
      </>}
      {tests?.total>0 && <p>Функциональные тесты выполнены в {tests.attempts} из {model.attempts} попыток.
        Пройдено {tests.passed} из {tests.total} проверок ({percent(tests.passed/tests.total)}).</p>}
    </section>}
  </>;
}
