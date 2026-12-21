import React from 'react';
import { Icon } from '../chrome/Chrome.jsx';
import { Badge } from '../core/Badge.jsx';
import { Tag } from '../core/Tag.jsx';
import { ConfigView } from './ConfigView.jsx';

const DIFF = { easy: ['лёгкая', 'ok'], medium: ['средняя', 'warn'], hard: ['сложная', 'unproven'] };
const plural = (n, one, few, many) => {
  const a = Math.abs(n) % 100, b = a % 10;
  if (a > 10 && a < 20) return many;
  if (b > 1 && b < 5) return few;
  return b === 1 ? one : many;
};

// исходы — та же палитра, что в воронке лидерборда и на карте
const OUTCOMES = [
  ['solved', 'решено', 'var(--axis-o)'],
  ['wrong', 'неверный ответ', '#d8b13e'],
  ['runtime', 'ошибка выполнения', '#dd7a3b'],
  ['token_limit','лимит ответа','var(--axis-s)'],
  ['refused','отказ','var(--ink-400)'],
  ['compile', 'не компилируется', 'var(--danger)'],
];

function SolveMeter({ stat, unit = 'моделей' }) {
  if (!stat || !stat.n) return null;
  const share = Math.round((stat.solved / stat.n) * 100);
  return (
    <div className="task-meter">
      <div className="cap"><b>{share}%</b><span> {unit==='моделей'?'решили':'успешно'} {stat.solved} из {stat.n} {unit}</span></div>
      <span className="track">
        {OUTCOMES.map(([key, label, color]) => {
          const n = stat.outcomes?.[key] || 0;
          return n ? <span key={key} title={`${label}: ${n}`} style={{ width: `${(n / stat.n) * 100}%`, background: color }} /> : null;
        })}
      </span>
    </div>
  );
}

// расшифровка полосы + чем именно кончались неудачные попытки
function FailureBreakdown({ stat, avgQ, unit = 'моделей' }) {
  if (!stat || !stat.n) return null;
  return (
    <div style={{ marginTop: 16, paddingTop: 14, borderTop: '1px solid var(--line)' }}>
      <div className="prism-eyebrow" style={{ marginBottom: 10 }}>Результаты · {stat.n} {unit==='моделей' ? unit : plural(stat.n,'попытка','попытки','попыток')}</div>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px 18px', marginBottom: 12 }}>
        {OUTCOMES.map(([key, label, color]) => {
          const n = stat.outcomes?.[key] || 0;
          if (!n) return null;
          return (
            <span key={key} style={{ display: 'inline-flex', alignItems: 'center', gap: 7, fontFamily: 'var(--font-mono)', fontSize: 12, color: 'var(--ink-300)' }}>
              <span style={{ width: 9, height: 9, borderRadius: 2, background: color }} />
              {label} — <span style={{ color: 'var(--ink-100)', fontWeight: 600 }}>{n}</span>
            </span>
          );
        })}
        {avgQ != null && (
          <span style={{ fontFamily: 'var(--font-mono)', fontSize: 12, color: 'var(--ink-300)' }}>
            средний балл Q — <span style={{ color: 'var(--ink-100)', fontWeight: 600 }}>{avgQ}</span>
          </span>
        )}
      </div>
    </div>
  );
}

export function TaskCatalogHeading({release}) {
  return <header className="task-catalog-heading">
    <h1>Открытые задачи PRISM-{release.version}</h1>
    <p>Открытых задач — {release.open}, закрытых — {release.closed}. На каждую задачу у модели {release.version==='1.0' ? 'одна попытка' : 'две независимые попытки'}.</p>
  </header>;
}

// Склеиваем переносы строк исходного YAML, сохраняя абзацы, списки и отступы кода.
function promptText(text) {
  return text.replace(/([^\n])\n(?!\s|[-*•] |\d+[.)] )/g,(match,last,offset,source)=>{
    const line=source.slice(source.lastIndexOf('\n',offset)+1,offset+1);
    return /^(\s|[-*•] |\d+[.)] )/.test(line) || last===':' ? match : last+' ';
  });
}

export const TaskRow = React.forwardRef(function TaskRow({ t, info, stat, tagLabels = {}, open, onToggle, unit, children }, ref) {
  const d = DIFF[info?.difficulty] || [info?.difficulty || '—', 'neutral'];
  const testsCount = info?.testsCount ?? (Array.isArray(info?.tests) ? info.tests.length : null);
  const tags = [...new Set([...(info?.tags?.skill || []), ...(info?.tags?.platform || [])])];
  const authors=info?.authors || [];
  const [copied,setCopied]=React.useState(false);
  async function copyLink() {
    try {
      await navigator.clipboard.writeText(location.href);
      setCopied(true);
      setTimeout(()=>setCopied(false),1600);
    } catch {window.prompt('Ссылка на задачу',location.href);}
  }

  return (
    <div ref={ref} className={`task-row${open ? ' is-open' : ''}`}>
      <button className="task-head" onClick={onToggle} aria-expanded={open}>
        <span className="task-id"><Tag color={t.category === 'B' ? 'p' : 'neutral'}>{t.id}</Tag></span>
        <span className="task-title">
          <span className="task-name">{t.name}</span>
          {!open && t.description && <span className="task-description">{t.description}</span>}
          <span className="task-facts">
            <span className={`tag is-diff diff-${info?.difficulty || 'none'}`}>{d[0]}</span>
            {testsCount != null && <span>{testsCount} {plural(testsCount, 'тест', 'теста', 'тестов')}</span>}
            {tags.map((x) => <span key={x} className="tag">{tagLabels[x] || x}</span>)}
          </span>
          {!open && authors.length>0 && <span className="task-author">
            {authors.length===1?'Автор':'Авторы'} · {authors.map(a=>a.name).join(', ')}
          </span>}
        </span>
        <span className="task-meter-cell">{stat?.n ? <SolveMeter stat={stat} unit={unit} /> : <span className="task-no-measurement">ещё нет измерений</span>}</span>
        <span className="task-diff"><Badge tone={d[1]} dot={false} size="sm">{d[0]}</Badge></span>
        <span className="task-chev"><Icon name={open ? 'arrowUp' : 'arrowDown'} size={15} /></span>
      </button>
      {open && info && (
        <div className="task-body">
          <div className="task-links">
            {info.source && <a href={'https://github.com/genlab-1c/prism/tree/main/'+info.source}>Пакет на GitHub ↗</a>}
            <button type="button" onClick={copyLink}>{copied?'Ссылка скопирована':'Скопировать ссылку'}</button>
          </div>
          <div className="prism-eyebrow" style={{ marginBottom: 8 }}>Условие задачи</div>
          {info.signature && <pre className="task-sig">{info.signature}</pre>}
          <p className="task-prompt">{promptText(info.prompt || 'условие недоступно')}</p>
          {info.config && <details className="task-config"><summary>Конфигурация 1С</summary>
            <ConfigView config={info.config}/>
          </details>}
          {children}
          <FailureBreakdown stat={stat} avgQ={stat?.avg?.Q} unit={unit} />
          {authors.length>0 && <span className="task-author">{authors.length===1?'Автор':'Авторы'} · {authors.map((a,i)=><React.Fragment key={a.name}>
              {i>0 && ', '}{a.github?.startsWith('https://github.com/') ? <a href={a.github}>{a.name}</a> : a.name}
            </React.Fragment>)}</span>}
        </div>
      )}
    </div>
  );
});
