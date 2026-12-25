import React from 'react';

const number=n=>n.toLocaleString('ru-RU');
const version=ref=>(ref.id || ref.profile)+' · '+ref.version;

export function GenerationPanel({info}) {
  const [expanded,setExpanded]=React.useState(false);
  if (!info) return null;
  const {params,code,context,environment,platform,tools}=info;
  const limit=context.limits;
  const overrides=Object.entries(params.overrides);
  const versions=[
    ['Промпты кода',version(code)],['Параметры',version(params)],
    ['Поиск метаданных',version(context)],['Промпт поиска',version(context.prompt)],
    ['Интерфейс инструментов',version(context.strategy)],
    ['Среда',environment],['Методика SMOP',info.constitution],['Протокол L1',info.protocol],
  ];
  return <section className="params" aria-label="Условия генерации">
    <div className="params-head">
    <h2>Условия генерации</h2>
    <dl className="params-stats">
      <div><dt>Попыток на задачу</dt><dd>{params.runs}</dd></div>
      <div><dt>Температура</dt><dd>{number(params.temperature)}</dd></div>
      <div><dt>Лимит ответа</dt><dd>{number(params.max_tokens)} ток.</dd></div>
    </dl>
    <button type="button" aria-expanded={expanded} onClick={()=>setExpanded(!expanded)}>
      {expanded?'Свернуть':'Версии и промпты'}
    </button>
    </div>
    {expanded && <>
    <h3>Поиск метаданных · категория B</h3>
    <p>1С:Предприятие {platform} · до {limit.rounds} раундов · до {limit.structures} {limit.unique_structures?'уникальных структур':'структур'}.</p>
    <p>До {number(limit.max_tokens)} токенов на ответ · температура {number(limit.temperature)}.</p>
    <dl className="params-versions">{versions.map(([label,value])=>
      <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
    {overrides.length>0 && <details>
      <summary>Исключения для моделей · {overrides.length}</summary>
      <dl className="params-versions">{overrides.map(([model,values])=>
        <div key={model}><dt>{model}</dt><dd>{[
          values.temperature!=null && 'Температура '+number(values.temperature),
          values.max_tokens!=null && number(values.max_tokens)+' ток.',
          values.runs!=null && 'Попыток '+values.runs,
        ].filter(Boolean).join(' · ')}</dd></div>)}</dl>
    </details>}
    <details>
      <summary>Системные промпты генерации кода</summary>
      {Object.entries(code.system).map(([category,text])=><React.Fragment key={category}>
        <h3>Категория {category}</h3><pre>{text.trim()}</pre>
      </React.Fragment>)}
    </details>
    <details>
      <summary>Инструкции для поиска метаданных</summary>
      <h3>Системный промпт</h3><pre>{info.search}</pre>
      <h3>Шаблон запроса</h3><pre>{info.user}</pre>
    </details>
    <details>
      <summary>Инструменты поиска · {tools.length}</summary>
      {tools.map(tool=><div key={tool.name}>
        <h3>{tool.name}</h3>
        <p>{tool.description}</p>
        <details><summary>Параметры вызова</summary><pre>{JSON.stringify(tool.parameters,null,2)}</pre></details>
      </div>)}
    </details>
    </>}
  </section>;
}
