import React from 'react';
import { Hint } from '../chrome/Hint.jsx';
import { tips, solvedColor } from '../leaderboard/columns.jsx';
import { VendorLogo } from './VendorLogo.jsx';
import { ModelRank } from './ModelLayout.jsx';
import { NarrativeFrame, VerdictRow } from './NarrativeCard.jsx';
import { formatCost } from '../../lib/insights.js';

const percent = (n,digits=1) => n == null ? '—' : n.toLocaleString('ru-RU',{maximumFractionDigits:digits,style:'percent'});
const axes = {Q:'Итоговый балл', S:'Синтаксис', M:'Семантика', O:'Оптимальность', P:'Платформа'};
const weightLabels = {open:'Открытые веса',proprietary:'Закрытые веса'};
function Datum({label,value,detail,tip,color}) {
  return <Hint text={tip} focusable>
    <span className="ms-label">{label}</span>
    <strong style={{color}}>{value}</strong>
    {detail && <span className="ms-detail">{detail}</span>}
  </Hint>;
}

const scoreColor = value => solvedColor(value == null ? null : value/10);

function ScoreProfile({model:m}) {
  return <div className="ms-scores" role="group" aria-label="Итоговый балл и оценки SMOP из 10">
    {Object.entries(axes).map(([axis,label])=>{
      const overall = axis==='Q';
      const value = overall ? m.qOverall : m[axis];
      const measured = m.report?.all.measured_tasks?.[axis];
      const detail = value==null ? ' Нет измерений.' :
        !overall && measured!=null ? ' Задач с измерением — '+measured+' из '+m.report.all.tasks+'.' : '';
      return <Hint key={axis} focusable text={tips[overall?'qOverall':axis]+detail}
        style={{'--axis':overall?'var(--brand)':'var(--axis-'+axis.toLowerCase()+')'}}>
        <span className="ms-label"><b>{axis}</b>{label}</span>
        <strong style={{color:scoreColor(value)}}>{value?.toFixed(2) ?? '—'}{overall && <small> / 10</small>}</strong>
        {value==null ? <small>нет замера</small> :
          <span aria-hidden="true" className="ms-track"><span style={{width:value*10+'%'}}/></span>}
      </Hint>;
    })}
  </div>;
}

function BankPart({group:g,title}) {
  const solved=g.attempts ? g.solved/g.attempts : null;
  return <div className="ms-part">
    <div><b>{title}</b><span className="ms-detail">Решено {g.solved} из {g.attempts} · принято {g.accepted}</span></div>
    <Hint focusable text={tips.solved}><strong style={{color:solvedColor(solved)}}>{percent(solved)}</strong></Hint>
    <Hint focusable text={tips.qOverall+' Здесь учтены только задачи этой части банка.'}>
      Q <strong style={{color:scoreColor(g.scores.Q)}}>{g.scores.Q?.toFixed(2) ?? '—'}</strong>
    </Hint>
  </div>;
}


export function ModelSummary({model:m, models, total}) {
  const r=m.report;
  const requests = r && r.stages.metadata.requests+r.stages.code.requests;
  const verified = requests>0 && r.status==='verified' && r.verified===requests;
  const weights=weightLabels[m.weights];
  const date=m.released?.split('-').reverse().join('.');
  return <NarrativeFrame podium={m.rank<=3}><div className="ms-card">
    <div className="ms-caption">
      <Hint text="Оценка решений на уровне L1 по методике SMOP. Условия и версии указаны в паспорте прогона." focusable>Разбор оценки · L1</Hint>
      <Hint text="Выпуск банка задач за декабрь 2026 года. Рейтинг и оценки относятся только к этому выпуску." focusable>PRISM-1.1 (1226)</Hint>
    </div>
    <div className="ms-identity">
      <VendorLogo vendor={m.vendor} name={m.name} size={50}/>
      <div>
        <h1>{m.name}{m.effort && <> <Hint text="Уровень рассуждений, запрошенный при обращении к модели." focusable>({m.effort})</Hint></>}</h1>
        <Hint text="Разработчик модели и доступность её весов для скачивания." focusable>{m.family}{weights && ' · '+weights}</Hint>
      </div>
      <Hint text={tips.rank+' Учитываются модели этого выпуска банка.'} focusable>
        <ModelRank rank={m.rank} numbered/>
        <span className="ms-detail">{total===1 ? 'из 1 модели' : 'из '+total+' по Q'}</span>
      </Hint>
    </div>
    <div className="ms-route">
      <Datum label="Дата выхода" value={date ?? '—'} tip="Дата выхода этой версии модели по каталогу PRISM."/>
      <Datum label="Провайдер" value={m.provider} tip="Сервис, через который PRISM обращался к модели при поиске метаданных и генерации кода."/>
      <Datum label="Инференс" value={<>{m.inference}{verified && <span className="ms-check"> ✓</span>}</>}
        tip={'Исполнитель запросов к модели. '+(r?.status==='direct' ? 'Прямой доступ через API.' :
          requests ? 'Маршрут подтверждён для '+r.verified+' из '+requests+' успешных запросов API.' : 'Сведения о подтверждении маршрута отсутствуют.')}/>
      {m.quantization && m.quantization!=='нет данных' && <Datum label="Квантование" value={m.quantization} tip="Точность весов, которую исполнитель сообщил в ответах API."/>}
    </div>
    <ScoreProfile model={m}/>
    <div className="ms-stats">
      <Datum label="Решено" color={solvedColor(m.solved)} value={percent(m.solved)} detail={m.passed+' из '+m.attempts+' попыток'} tip={tips.solved}/>
      <Datum label="Принято" color={solvedColor(m.accepted)} value={percent(m.accepted)} detail={m.acceptedCount+' из '+m.attempts+' попыток'} tip={tips.accepted}/>
      <Datum label="Охват SMOP" value={percent(m.coverage)} detail={m.axesDone+' из '+m.axesTotal+' оценок по осям'} tip={tips.coverage}/>
      <Datum label="Разброс ΔQ" value={m.spread?.toFixed(2) ?? '—'} detail={m.spread==null ? 'недостаточно данных' : 'средняя разница в баллах'} tip={tips.spread}/>
    </div>
    {r && <div className="ms-splits">
      <BankPart group={r.open} title="Открытые задачи"/>
      <BankPart group={r.holdout} title="Закрытые задачи"/>
    </div>}
    <div className="ms-econ">
      <Datum label="Цена попытки" value={formatCost(r?.all.cost_usd/m.attempts)}
        tip={'Затраты на поиск и генерацию за весь прогон, делённые на число испытаний. '+(r?.all.cost_usd==null?'Нет данных.':r.all.cost_source==='api'?'По данным API.':'Расчёт по тарифу.')}/>
      <Datum label="Медиана времени" value={r?.median_seconds!=null ? r.median_seconds.toFixed(1)+' с':'—'}
        tip="Медиана длительности попытки с учётом поиска метаданных и генерации."/>
      <Datum label="Токены за попытку" value={m.tokens==null?'—':Math.round(m.tokens/m.attempts).toLocaleString('ru-RU')}
        tip="Среднее число входных и выходных токенов поиска и генерации, включая рассуждения."/>
    </div>
    {models.length>1 && <div className="ms-neighbors">
      {models.filter(x=>Math.abs(x.rank-m.rank)===1).map(x=>
        <VerdictRow key={x.id} label={x.rank<m.rank?'Выше по Q':'Ниже по Q'} color="var(--ink-300)"
          names={[x.name+(x.effort?' ('+x.effort+')':'')+' · '+x.qOverall.toFixed(2)]}
          mHref={()=>import.meta.env.BASE_URL+'m/1.1/'+x.id+'/'}/>)}
    </div>}
  </div></NarrativeFrame>;
}
