import React from 'react';
import { Hint } from '../chrome/Hint.jsx';
import { tips } from '../leaderboard/columns.jsx';
import { VendorLogo } from './VendorLogo.jsx';
import { ModelRank } from './ModelLayout.jsx';
import { NarrativeFrame, CatBlock, EconStat, VerdictRow } from './NarrativeCard.jsx';
import { formatCost } from '../../lib/insights.js';

const percent = (n,digits=1) => n == null ? '—' : n.toLocaleString('ru-RU',{maximumFractionDigits:digits,style:'percent'});
const axes = {Q:'Итог', S:'Синтаксис', M:'Семантика', O:'Оптимальность', P:'Платформа'};
const weightLabels = {open:'Открытые веса',proprietary:'Закрытые веса'};
function Datum({label,value,detail,tip}) {
  return <Hint text={tip} focusable>
    <span className="ms-label">{label}</span>
    <strong>{value}</strong>
    {detail && <span className="ms-detail">{detail}</span>}
  </Hint>;
}

function SummaryText({model:m}) {
  const f = m.report?.outcomes;
  if (!f) return null;
  const counts = {compile:'Ошибки компиляции',runtime:'Ошибки выполнения',wrong:'Неверные ответы',
    token_limit:'Достижение лимита ответа',refused:'Отказы модели'};
  const most = Object.keys(counts).filter(k=>f[k]).sort((a,b)=>f[b]-f[a])[0];
  const lead = m.passed ? 'Все функциональные проверки пройдены в '+m.passed+' из '+m.attempts+' попыток.'
    : 'Ни одна из '+m.attempts+' попыток не прошла все функциональные проверки.';
  return <p className="ms-summary">{lead}
    {most && ' '+counts[most]+' — '+f[most]+' из '+m.attempts+' ('+percent(f[most]/m.attempts)+').'}
    {m.O==null && ' Оптимальность не измерена.'}
  </p>;
}

export function ModelSummary({model:m, models, total}) {
  const r=m.report, tests=r?.tests;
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
    <SummaryText model={m}/>
    <div className="ms-scores">
      {[...'SMOP'].map(axis=><Hint key={axis} text={tips[axis]+' Задач с измерением — '+(r?.all.measured_tasks?.[axis] ?? '—')+'.'} focusable>
        <b style={{color:'var(--axis-'+axis.toLowerCase()+')'}}>{axis}</b> {axes[axis]} <strong>{m[axis]?.toFixed(2) ?? '—'}</strong>
      </Hint>)}
    </div>
    {r && <div className="ms-splits">{[[r.open,'Открытые задачи'],[r.holdout,'Закрытые задачи']].map(([g,title])=>
      <CatBlock key={title} title={title} desc={'Решено попыток — '+g.solved+' из '+g.attempts+' · принято '+g.accepted}
        solved={g.solved/g.attempts} result={<Hint focusable text={tips.solved+' '+tips.qOverall}>{percent(g.solved/g.attempts)} решено · Q {g.scores.Q?.toFixed(2) ?? '—'}</Hint>}/>
    )}</div>}
    <div className="ms-stats">
      <Datum label="Решено" value={percent(m.solved)} detail={m.passed+' / '+m.attempts} tip={tips.solved}/>
      <Datum label="Пройдено тестов" value={tests?.total ? percent(tests.passed/tests.total,2) : '—'}
        detail={tests?.total ? tests.passed+' / '+tests.total : 'нет измерений'}
        tip={tests?.total ? 'Пройденные функциональные тесты среди фактически учтённых. Попыток с тестами — '+tests.attempts+' из '+m.attempts+'. Проверка блокировки и нагрузка сюда не входят.' : 'Нет зарегистрированных функциональных тестов.'}/>
      <Datum label="Принято" value={percent(m.accepted)} detail={m.acceptedCount+' / '+m.attempts} tip={tips.accepted}/>
      <Datum label="Охват SMOP" value={percent(m.coverage)} detail={m.axesDone+' / '+m.axesTotal} tip={tips.coverage}/>
      <Datum label="Разброс ΔQ" value={m.spread?.toFixed(2) ?? '—'} detail={(m.pairs ?? '—')+' / '+m.attempts/2+' пар'} tip={tips.spread}/>
    </div>
    <div className="ms-econ">
      <Hint focusable text="Затраты на поиск и генерацию за весь прогон, делённые на число испытаний.">
        <EconStat label="Цена попытки" icon="zap" value={formatCost(r?.all.cost_usd/m.attempts)} meaning={r?.all.cost_usd==null?'нет данных':r.all.cost_source==='api'?'по данным API':'по тарифу'}/>
      </Hint>
      <Hint focusable text="Медиана длительности попытки с учётом поиска метаданных и генерации.">
        <EconStat label="Время" icon="clock" value={r?.median_seconds!=null ? r.median_seconds.toFixed(1)+' с':'—'} meaning="медиана"/>
      </Hint>
      <Hint focusable text="Все входные и выходные токены поиска и генерации, включая рассуждения.">
        <EconStat label="Токены" value={m.tokens==null?'—':Math.round(m.tokens/m.attempts).toLocaleString('ru-RU')} meaning="в среднем за попытку"/>
      </Hint>
      <Hint focusable text={tips.qOverall}><EconStat label="Общая оценка" value={m.qOverall?.toFixed(2)+' / 10'} meaning={m.axesDone+' из '+m.axesTotal+' осей'} tone="var(--brand)"/></Hint>
    </div>
    {models.length>1 && <div className="ms-neighbors">
      {models.filter(x=>Math.abs(x.rank-m.rank)===1).map(x=>
        <VerdictRow key={x.id} label={x.rank<m.rank?'Выше по Q':'Ниже по Q'} color="var(--ink-300)"
          names={[x.name+(x.effort?' ('+x.effort+')':'')+' · '+x.qOverall.toFixed(2)]}
          mHref={()=>import.meta.env.BASE_URL+'m/1.1/'+x.id+'/'}/>)}
    </div>}
  </div></NarrativeFrame>;
}
