import React from 'react';
import { createPortal } from 'react-dom';
import { DONATE_URL } from '../lib/links.js';
import '../styles/tour.css';

const base=import.meta.env.BASE_URL;
const inspector='inspector/?model=deepseek-v4.1-flash-1214&task=';
const slides=[
  ['intro','Выпуск 2.0.0','Встречайте PRISM 2.0','Мы выпустили крупнейшее обновление PRISM с момента запуска проекта и открыли новый банк задач PRISM-1.1. Переработали архитектуру, расширили возможности для экспериментов и сделали оценку моделей прозрачнее и воспроизводимее.'],
  ['difficulty','PRISM-1.1','Новый уровень сложности','В первом выпуске 17 из 65 моделей набрали больше 9 баллов. В PRISM-1.1 мы усложнили задачи. Теперь нужно сочетать несколько механизмов 1С и учитывать нагрузку.','tasks/?bank=1.1','Посмотреть задачи'],
  ['trace','Трасса','Что модель узнала о конфигурации?','Прежде чем писать код, DeepSeek ищет справочник «Номенклатура». PRISM сохраняет каждый вызов инструмента и ответ. В инспекторе можно восстановить контекст, который получила модель.',inspector+'P1-1-001&run=1&panel=trace','Изучить трассу'],
  ['compare','Инспектор','Одна задача, две попытки','В задаче об инвентаризации DeepSeek сначала обратился к несуществующему полю «Эксклюзивный». Во второй попытке прошёл все проверки и получил 10 по каждой оси SMOP. В рейтинге учитываются обе попытки.',inspector+'P1-1-010&panel=score&compare=deepseek-v4.1-flash-1214&second=2','Сравнить решения'],
  ['banks','Банки задач','Каждый выпуск задаёт свои правила','Подключите свой банк задач. Для каждого выпуска можно выбрать среду исполнения, версии промптов, конституции SMOP и протокола оценки L1. Для нового формата задач можно создать отдельную серию.','docs/creating-release/','Как создать выпуск'],
  ['search','Поиск метаданных','Способ поиска можно заменить','В PRISM-1.0 модель запрашивает по одной структуре. В PRISM-1.1 можно получить несколько за один вызов. Для своей стратегии можно подключить другие инструменты и инструкции, сохранив промпт генерации кода.','docs/context/','Как устроен поиск'],
  ['route','Инференс','Сколько токенов стоит решение?','При сопоставлении прайса 37 % токенов ушло на поиск метаданных. PRISM сохраняет провайдера, исполнителя и режим рассуждений. Для поиска и генерации можно закрепить один маршрут инференса.',inspector+'P1-1-001&run=1&panel=usage','Разобрать расходы'],
  ['cli','Эксперимент','Запустите собственную проверку','Начните с проверки окружения и списка задач. Команда с --dry-run покажет план без обращения к модели. Для реального запуска можно задать бюджет, а после остановки продолжить с сохранёнными ответами.','docs/guide-first-experiment/','Первый эксперимент'],
  ['docs','Документация','От первого запуска до своего банка','Мы заново собрали документацию и добавили полнотекстовый поиск. Руководства, справочник CLI, паспорта выпусков, архитектурные решения и исследования теперь доступны из одного раздела.','docs/','Открыть документацию'],
  ['support','Спасибо, что вы с нами','Давайте развивать PRISM вместе','Впереди новые задачи, исследования ИИ-агентов и исправление ошибок. Присылайте задачи и отзывы. Финансовая поддержка поможет протестировать больше моделей.'],
];
const history=[
  'b430ccd  version code prompts, discovery and parameters independently',
  'e63b235  rotate the entire holdout at the next release',
  '71c89f6  pin generation inputs and track interrupted trials',
  '34b6f26  export generation profiles and open trial diagnostics',
  '261138a  inspect and compare PRISM 1.1 solutions',
  '4578b3a  unify task catalogs and execution maps across releases',
];
function Scene({name}) {
  const frame=(name,cls='')=><img alt="" className={cls} src={base+'tour/'+name+'.webp'}/>;
  if(name==='intro') return <>
    <div aria-hidden="true" className="rt-matrix">{Array.from({length:360},(_,i)=><i key={i} style={{opacity:(1+Math.sin(i*7919))/2}}/>)}</div>
    <div aria-hidden="true" className="rt-log">{history.map(line=><div key={line}>{line}</div>)}</div>
    <div className="rt-intro"><small>21 ДЕКАБРЯ 2026</small><strong>PRISM <em>2.0</em></strong>
      <span>167 коммитов · 1 106 файлов · 2 банка задач</span></div>
  </>;
  if(name==='difficulty') return <>
    <div className="rt-old-map" aria-hidden="true">
      <img src={base+'tour/prism10.svg'} alt=""/>
      <small>PRISM-1.0 · 35 задач × 65 моделей</small>
    </div>
    <div className="rt-banks">
      <div><strong>PRISM-1.0</strong><span>Базовые задачи</span><span>1С 8.3</span><span>1 попытка</span><span>35 открытых</span></div>
      <div><strong>PRISM-1.1</strong><span>Прикладные сценарии</span><span>1С 8.5</span><span>2 попытки</span><span>16 открытых</span><span>10 закрытых</span></div>
    </div>
  </>;
  if(name==='cli') return <div className="rt-terminal">
    <small>PRISM CLI　 /　 ЛОКАЛЬНЫЙ ПЛАН</small>
    {['doctor','tasks','run --tasks P1-1-001 --mock --score later --dry-run'].map((cmd,i)=>
      <div key={cmd} style={{animationDelay:i*1.1+'s'}}><em>$</em> uv run prism {cmd}</div>)}
  </div>;
  if(name==='banks') return <div className="rt-spec">
    <div className="rt-series"><b>Серия 1</b><span>Серия 2 · в разработке</span></div>
    {[['Выпуск','PRISM-1.0','PRISM-1.1'],['1С:Предприятие','8.3.27','8.5.4'],['Промпты кода','1.0.0','2.0.0'],
      ['Поиск','1.0.0','2.0.0'],['Конституция SMOP','1.3.0','1.4.0'],['Протокол L1','1.4.0','1.5.0']].map(([label,a,b],i)=>
      <div key={label} className="rt-line" style={{animationDelay:i*.19+'s'}}><span>{label}</span><b>{a}</b><b>{b}</b></div>)}
  </div>;
  if(name==='search') return <div className="rt-search">
    {[false,true].map(batch=><div key={String(batch)}>
      <small>{batch?'Пакетный · 2.0.0':'Последовательный · 1.0.0'}</small>
      <div className={batch?'rt-batch':'rt-sequence'}>
        {['Товары','Цены','Остатки'].map((v,i)=><span key={v} style={{animationDelay:(batch?2.3:i*.7)+'s'}}>{v}</span>)}
      </div>
      <b>{batch?'1 вызов':'3 вызова'}</b>
    </div>)}
  </div>;
  if(name==='route') return <div className="rt-route">
    <small>P1-1-001　 /　 Попытка 1</small>
    <strong>DeepSeek V4.1 Flash 1214</strong>
    <div className="rt-path"><span>OpenRouter</span><i/><span>DeepInfra</span><em>medium</em></div>
    <div className="rt-meter"><i/><i/></div>
    <div className="rt-totals"><span>Поиск <b>4 305</b></span><span>Код <b>7 210</b></span><span>Токенов <b>11 515</b></span></div>
  </div>;
  if(name==='docs') return <div className="rt-library">
    <div className="rt-query"><span>Поиск метаданных</span></div>
    {[['Методология','Поиск метаданных'],['Архитектура','ADR-0018 · Архитектура поиска метаданных'],['Выпуски','Паспорт PRISM-1.1']].map(([group,name],i)=>
      <div key={name} className="rt-result" style={{animationDelay:(1.25+i*.23)+'s'}}><small>{group}</small>{name}</div>)}
  </div>;
  if(name==='support') return <div className="rt-thanks"><span>Спасибо каждому, кто пользуется PRISM, участвует в разработке, делится результатами, рассказывает о проекте и поддерживает его развитие.</span><small>Данила Андреев · автор PRISM</small></div>;
  const trace=name==='trace';
  return <div className="rt-shot"><div className={trace?'rt-camera rt-trace':'rt-camera'}>
    {frame(trace?'trace':'error')}
    {!trace && frame('success','rt-second')}
    <svg viewBox="0 0 24 28"><path d="M2 2L22 17L13 18L9 26Z" fill="white" stroke="#071125" strokeWidth="1.5"/></svg>
  </div></div>;
}

export default function ReleaseTour({close}) {
  const dialog=React.useRef(null),touch=React.useRef(null);
  const [index,set]=React.useState(0),[paused,pause]=React.useState(false);
  const last=index===slides.length-1;
  const [name,label,title,text,url,link]=slides[index];
  React.useEffect(()=>{
    const el=dialog.current, html=document.documentElement,old=html.style.overflow;
    el.showModal();
    html.style.overflow='hidden';
    return ()=>{el.close();html.style.overflow=old;};
  },[]);
  const move=d=>set(i=>Math.max(0,Math.min(slides.length-1,i+d)));
  return createPortal(<dialog ref={dialog} className="rt" aria-labelledby="rt-title"
    onCancel={close} onClick={e=>{if(e.target===dialog.current) close();}}
    onKeyDown={e=>{if(e.key==='ArrowRight')move(1);if(e.key==='ArrowLeft')move(-1);}}
    onTouchStart={e=>{touch.current=e.touches[0];}}
    onTouchEnd={e=>{
      const a=touch.current,b=e.changedTouches[0];
      if(a && Math.abs(a.clientX-b.clientX)>Math.max(55,Math.abs(a.clientY-b.clientY)*1.5))move(Math.sign(a.clientX-b.clientX));
    }}>
    <div className="rt-inner">
      <div className="rt-bar"><b>{String(index+1).padStart(2,'0')} / {slides.length}</b> {label}
        {!last && <button className="rt-skip" onClick={()=>set(index<4?4:1)}>{index<4?'К устройству PRISM':'К задачам'}</button>}
        <button className="rt-x" aria-label="Закрыть" onClick={close}>×</button></div>
      <div key={index} className={'rt-stage'+(paused?' rt-paused':'')}><Scene name={name}/></div>
      <div className="rt-copy" aria-live="polite">
        <h2 id="rt-title">{title}</h2><p>{text}</p>
        {name==='difficulty' && <p className="rt-holdout"><a href={base+'docs/holdout/'} onClick={close}>Holdout</a> проверяет модели на неопубликованных задачах. При открытии PRISM-1.2 мы раскроем все 10 закрытых задач 1.1 и полностью обновим закрытый набор.</p>}
        {url && <a href={base+url} onClick={close}>{link} →</a>}
        {last && <div className="rt-actions"><a className="rt-primary" target="_blank" rel="noopener noreferrer" href={DONATE_URL}>Поддержать PRISM ↗</a>
          <a href={base+'docs/contributing/'} onClick={close}>Как участвовать</a></div>}
      </div>
      <div className="rt-steps">{slides.map(([,name],i)=><button key={name} onClick={()=>set(i)} title={name} aria-label={name} aria-current={index===i?'step':undefined} className={i<=index?'rt-lit':''}/>)}</div>
      <div className="rt-foot">
        <button onClick={close}>Закрыть</button>
        {!last && <button className="rt-pause" onClick={()=>pause(!paused)}>{paused?'Продолжить':'Пауза'}</button>}
        <button disabled={!index} onClick={()=>move(-1)}>Назад</button>
        {last?<a className="rt-primary" onClick={close} href={base}>К рейтингу</a>:<button className="rt-primary" onClick={()=>move(1)}>Далее →</button>}
      </div>
    </div>
  </dialog>,document.body);
}
