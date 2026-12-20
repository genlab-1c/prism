import React from 'react';
import { Hint } from '../chrome/Hint.jsx';
import { tips } from '../leaderboard/columns.jsx';
import { VendorLogo } from './VendorLogo.jsx';
import { ModelRank } from './ModelLayout.jsx';
import { ScoreBar } from './ScoreBar.jsx';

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

export function ModelSummary({model:m, total}) {
  const r=m.report, tests=r?.tests;
  const requests = r && r.stages.metadata.requests+r.stages.code.requests;
  const verified = requests>0 && r.status==='verified' && r.verified===requests;
  const weights=weightLabels[m.weights];
  const date=m.released?.split('-').reverse().join('.');
  return <div id="prism-verdict-card" className="ms-card">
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
    <div className="ms-axes">
      {Object.entries(axes).map(([axis,label])=>{
        const key=axis==='Q'?'qOverall':axis;
        const val=m[key];
        return <Hint key={axis} text={tips[key]+(val==null?' Прочерк означает отсутствие измерения.':'')} focusable>
          <span className="ms-label"><b style={{color:axis==='Q'?'var(--brand)':'var(--axis-'+axis.toLowerCase()+')'}}>{axis}</b> {label}</span>
          <strong>{val?.toFixed(2) ?? '—'}</strong>
          <ScoreBar axis={axis} value={val ?? 0} showLetter={false} showValue={false} height={5}/>
        </Hint>;
      })}
    </div>
    <div className="ms-stats">
      <Datum label="Решено" value={percent(m.solved)} detail={m.passed+' / '+m.attempts} tip={tips.solved}/>
      <Datum label="Пройдено тестов" value={tests?.total ? percent(tests.passed/tests.total,2) : '—'}
        detail={tests?.total ? tests.passed+' / '+tests.total : 'нет измерений'}
        tip={tests?.total ? 'Пройденные функциональные тесты среди фактически учтённых. Попыток с тестами — '+tests.attempts+' из '+m.attempts+'. Проверка блокировки и нагрузка сюда не входят.' : 'Нет зарегистрированных функциональных тестов.'}/>
      <Datum label="Принято" value={percent(m.accepted)} detail={m.acceptedCount+' / '+m.attempts} tip={tips.accepted}/>
      <Datum label="Охват SMOP" value={percent(m.coverage)} detail={m.axesDone+' / '+m.axesTotal} tip={tips.coverage}/>
      <Datum label="Разброс ΔQ" value={m.spread?.toFixed(2) ?? '—'} detail={(m.pairs ?? '—')+' / '+m.attempts/2+' пар'} tip={tips.spread}/>
    </div>
    <SummaryText model={m}/>
  </div>;
}
