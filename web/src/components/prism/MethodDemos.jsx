/* Пошаговый разбор реальных генераций по осям SMOP. */
import React from 'react';
import { FilterDropdown } from '../chrome/FilterDropdown.jsx';
import { useIsMobile } from '../../lib/useMediaQuery.js';
import '../../styles/method-demo.css';
import demoLogs from '../../data/method_demo.json';

const BASE = import.meta.env.BASE_URL;

const AXC = {
  S: ['var(--axis-s)', 'var(--axis-s-soft)'], M: ['var(--axis-m)', 'var(--axis-m-soft)'],
  O: ['var(--axis-o)', 'var(--axis-o-soft)'], P: ['var(--axis-p)', 'var(--axis-p-soft)'],
};
const AXIS_NAME = { S: 'синтаксис', M: 'смысл', O: 'оптимальность', P: 'платформа 1С' };
const AXIS_Q = {
  S: 'Код вообще собирается?',
  M: 'Скрытые тесты проходят?',
  O: 'Выдержит ли рост базы?',
  P: 'Обращается к тому, что есть в базе?',
};

const mono = { fontFamily: 'var(--font-mono)' };
const card = { border: '1px solid var(--line)', borderRadius: 12, background: 'var(--surface)', margin: '22px 0', overflow: 'hidden' };
const eyebrow = { ...mono, fontSize: 10.5, fontWeight: 700, letterSpacing: '0.06em', textTransform: 'uppercase', color: 'var(--ink-400)' };

// Одна модель может встречаться в нескольких примерах.
const genCache = new Map();
function loadGen(id) {
  if (!genCache.has(id)) {
    genCache.set(id, fetch(`${BASE}data/gen/${id}.json`).then((r) => (r.ok ? r.json() : Promise.reject(r.status))));
  }
  return genCache.get(id);
}
function useGenTasks(refs) {
  const [state, setState] = React.useState({ items: null, err: false });
  React.useEffect(() => {
    let alive = true;
    Promise.all(refs.map(({ model, task }) => loadGen(model).then((g) => {
      const t = g.tasks.find((x) => x.taskId === task);
      if (!t) throw new Error(`${model}/${task}`);
      return { ...t, modelName: g.name };
    })))
      .then((items) => alive && setState({ items, err: false }))
      .catch(() => alive && setState({ items: null, err: true }));
    return () => { alive = false; };
  }, []);
  return state;
}

const CASES = [
  { model: 'gpt-5-mini', task: 'B10', title: 'Не собирается' },
  { model: 'yandexgpt-5-lite', task: 'B10', title: 'Выдуманное поле' },
  { model: 'deepseek-v4-pro-0813', task: 'B2', title: 'Запрос в цикле' },
  { model: 'claude-sonnet-4-6', task: 'A1', title: 'Медленный алгоритм' },
  { model: 'claude-opus-5-5', task: 'B2', title: 'Чисто по всем осям' },
];
const caseOptions = CASES.map((item, index) => ({ key: index, label: item.title }));
const AXES = ['S', 'M', 'O', 'P'];

// Сырые логи прогонов (scripts/build-method-demo.py) и условия задач с тестами (как на странице модели).
let auxPromise = null;
function useAux() {
  const [aux, setAux] = React.useState(null);
  React.useEffect(() => {
    // Логи лежат в src/data и попадают в сборку: public/data пересоздаётся на билде, а логи
    // берутся из локального кэша замеров, которого на сборочной машине нет.
    auxPromise ||= fetch(`${BASE}data/tasks.json`).then((r) => (r.ok ? r.json() : {})).catch(() => ({}))
      .then((tasks) => ({ logs: demoLogs, tasks }));
    let alive = true;
    auxPromise.then((a) => alive && setAux(a));
    return () => { alive = false; };
  }, []);
  return aux;
}

// Какие строки кода подсвечивать на шаге: ошибки сборки — на S, ошибки обращения к платформе — на P.
const linesFor = (t, ax) => {
  if (!t.errorLines?.length) return [];
  if (ax === 'S' && t.diag.outcome === 'compile') return t.errorLines;
  if ((ax === 'P' || ax === 'M') && t.diag.outcome === 'runtime') return t.errorLines;
  return [];
};

function CodeBox({ html, lines, maxHeight }) {
  const ref = React.useRef(null);
  React.useEffect(() => {
    const root = ref.current;
    if (!root) return;
    const all = root.querySelectorAll('.line');
    all.forEach((n) => n.classList.remove('code-error-line'));
    let first = null;
    for (const i of lines) { const ln = all[i - 1]; if (ln) { ln.classList.add('code-error-line'); first ||= ln; } }
    if (first) {
      const top = first.getBoundingClientRect().top - root.getBoundingClientRect().top + root.scrollTop;
      root.scrollTo({ top: Math.max(0, top - root.clientHeight / 2), behavior: 'smooth' });
    }
  }, [html, lines.join(',')]);
  return <div ref={ref} className="code-pane" style={{ maxHeight }} dangerouslySetInnerHTML={{ __html: html }} />;
}

function AxisStep({ it, state, onClick }) {
  const [c, soft] = AXC[it.ax];
  const na = it.score == null;
  const scColor = na ? 'var(--ink-400)' : it.tag === 'full' ? 'var(--axis-o)' : 'var(--danger)';
  const open = state !== 'future';
  const Element = onClick ? 'button' : 'div';
  return (
    <Element onClick={onClick} style={{
      display: 'grid', gridTemplateColumns: '28px 1fr auto', gap: 10, alignItems: 'start', width: '100%', textAlign: 'left',
      padding: '10px 12px', borderRadius: 10, cursor: onClick ? 'pointer' : undefined, font: 'inherit',
      border: `1px solid ${state === 'current' ? c : 'var(--line-soft)'}`,
      background: state === 'current' ? 'var(--surface-sunken)' : 'transparent',
      opacity: open ? 1 : 0.45, transition: 'opacity .25s, border-color .25s, background .25s',
    }}>
      <span style={{ width: 26, height: 26, borderRadius: 7, background: soft, color: c, display: 'inline-flex', alignItems: 'center', justifyContent: 'center', ...mono, fontWeight: 700, fontSize: 12.5 }}>{it.ax}</span>
      <span style={{ minWidth: 0 }}>
        <span style={{ display: 'block', fontSize: 11, color: 'var(--ink-400)', ...mono }}>{AXIS_NAME[it.ax]} · {AXIS_Q[it.ax]}</span>
        <span style={{ display: 'block', fontSize: 13.5, fontWeight: 600, color: 'var(--ink-100)', marginTop: 2, lineHeight: 1.3 }}>{open ? it.head : '…'}</span>
        {state === 'current' && <span style={{ display: 'block', fontSize: 12, color: 'var(--ink-300)', marginTop: 3, lineHeight: 1.45 }}>{it.metric}</span>}
      </span>
      <span style={{ ...mono, fontVariantNumeric: 'tabular-nums', fontSize: 17, fontWeight: 700, color: open ? scColor : 'var(--ink-400)', minWidth: 34, textAlign: 'right' }}>
        {open ? (na ? 'N/A' : it.score) : '?'}
      </span>
    </Element>
  );
}

function ConsoleTab({ label, active, onClick }) {
  return (
    <button type="button" aria-pressed={active} onClick={onClick} style={{
      font: 'inherit', ...mono, fontSize: 12, fontWeight: active ? 600 : 500, background: 'none', border: 'none', cursor: 'pointer',
      padding: '9px 2px', color: active ? 'var(--ink-100)' : 'var(--ink-400)',
      borderBottom: `2px solid ${active ? 'var(--brand)' : 'transparent'}`,
    }}>{label}</button>
  );
}

// Что видел харнесс на шаге: сырые логи прогона этой оси; на шаге M — ещё и сами скрытые тесты.
function StepConsole({ ax, t, logs, info, TestCases }) {
  const hasTests = ax === 'M' && Boolean(info?.tests?.length || info?.testsHtml);
  const [tab, setTab] = React.useState(hasTests ? 'tests' : 'log');
  React.useEffect(() => { setTab(hasTests ? 'tests' : 'log'); }, [ax, t.taskId, t.modelName, hasTests]);
  const entries = logs?.[ax] || [];
  const SRC = { S: 'компилятор', M: 'прогон тестов', O: t.category === 'A' ? 'codestat' : 'техжурнал 1С', P: 'платформа 1С' };
  return (
    <div style={{ borderTop: '1px solid var(--line)' }}>
      <div className="method-demo-console-head">
        <div className="method-demo-console-tabs">
          {hasTests && <ConsoleTab label={`Тесты${info.tests ? ` · ${info.tests.length}` : ''}`} active={tab === 'tests'} onClick={() => setTab('tests')} />}
          <ConsoleTab label={`Лог · ${SRC[ax]}`} active={tab === 'log'} onClick={() => setTab('log')} />
        </div>
        {tab === 'log' && <span className="method-demo-console-note">Сырой вывод<span>, как его видел харнесс</span></span>}
      </div>
      {tab === 'tests' && hasTests && (
        info.tests?.length && TestCases
          ? <div style={{ maxHeight: 300, overflow: 'auto' }}>
              <TestCases cases={info.tests} failed={t.diag.failedIdx || []} passed={t.diag.tests?.passed} total={t.diag.tests?.total} />
            </div>
          : <CodeBox html={info.testsHtml} lines={[]} maxHeight={300} />
      )}
      {tab === 'log' && (
        <div style={{ maxHeight: 300, overflow: 'auto', background: 'var(--surface-sunken)' }}>
          {entries.length
            ? entries.map((e, i) => (
              <div key={i} style={{ padding: '10px 14px', borderTop: i ? '1px dashed var(--line-soft)' : 'none' }}>
                <div style={{ ...mono, fontSize: 10.5, color: 'var(--ink-400)', marginBottom: 5 }}>$ {e.src}</div>
                <pre style={{ margin: 0, ...mono, fontSize: 12, lineHeight: 1.55, color: 'var(--ink-200)', whiteSpace: 'pre-wrap', wordBreak: 'break-word', background: 'none', padding: 0, border: 'none' }}>{e.text}</pre>
              </div>
            ))
            : <div style={{ padding: '18px 14px', ...mono, fontSize: 12, color: 'var(--ink-400)' }}>
                {logs ? 'на этой оси прогона не было: ось не измерялась' : 'логи не выгружены'}
              </div>}
        </div>
      )}
    </div>
  );
}

export function GenWalkthrough() {
  const { items, err } = useGenTasks(CASES);
  const aux = useAux();
  const mobile = useIsMobile();
  const [codeOpen, setCodeOpen] = React.useState(false);
  const codeId = React.useId();
  const [ci, setCi] = React.useState(0);
  const [step, setStep] = React.useState(0); // индекс оси; = axes.length — итог Q
  // TestCases живёт на странице модели; берём оттуда лениво, чтобы не тянуть весь экран модели сразу
  const [TC, setTC] = React.useState(null);
  React.useEffect(() => { import('../screens/ModelDetail.jsx').then((m) => setTC(() => m.TestCases)); }, []);
  if (err) return <p role="status">Не удалось загрузить примеры генераций.</p>;
  if (!items) return <div style={{ ...card, height: 420 }} />;

  const t = items[ci];
  const byAx = Object.fromEntries(t.breakdown.map((b) => [b.ax, b]));
  const axes = AXES.filter((a) => byAx[a]); // у кат. A оси P нет
  const done = step >= axes.length;
  const cur = axes[Math.min(step, axes.length - 1)];
  const pick = (i) => { setCi(i); setStep(0); setCodeOpen(false); };
  const key = `${CASES[ci].model}/${CASES[ci].task}`;

  const code = <CodeBox html={t.codeHtml} lines={done ? t.errorLines || [] : linesFor(t, cur)} maxHeight={mobile ? 'none' : undefined} />;
  const stepConsole = <StepConsole ax={cur} t={t} logs={aux?.logs?.[key]?.logs} info={aux?.tasks?.[t.taskId]} TestCases={TC} />;
  return (
    <div style={card} className="method-demo">
      <div style={{ padding: '14px 18px 10px', borderBottom: '1px solid var(--line)' }}>
        <div style={eyebrow}>разбор настоящей генерации · шаг за шагом</div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 10 }}>
          {mobile ? <FilterDropdown label="Пример" value={ci} onChange={pick} options={caseOptions} grow /> : CASES.map((c, i) => (
            <button key={c.model + c.task} onClick={() => pick(i)} style={{
              font: 'inherit', fontSize: 12.5, padding: '6px 11px', borderRadius: 999, cursor: 'pointer',
              border: `1px solid ${i === ci ? 'var(--brand)' : 'var(--line)'}`,
              background: i === ci ? 'var(--surface-sunken)' : 'transparent',
              color: i === ci ? 'var(--ink-100)' : 'var(--ink-300)', fontWeight: i === ci ? 600 : 500,
            }}>{c.title}</button>
          ))}
        </div>
        <div style={{ fontSize: 12.5, color: 'var(--ink-400)', marginTop: 9 }}>
          <b style={{ color: 'var(--ink-200)' }}>{t.modelName}</b> · задача {t.taskId} «{t.taskName}» · категория {t.category}
        </div>
      </div>

      <div className="method-demo-layout">
        {!mobile && <div className="method-demo-source">{code}</div>}
        <div className="method-demo-steps">
          {mobile && <div className="method-demo-axis-picker" role="group" aria-label="Шаг разбора">
            {[...axes, 'Q'].map((ax, i) => (
              <button type="button" key={ax} aria-pressed={i === step}
                aria-label={ax === 'Q' ? 'Q — итог' : `${ax} — ${AXIS_NAME[ax]}`}
                onClick={() => setStep(i)}>{ax}</button>
            ))}
          </div>}
          {mobile
            ? !done && <AxisStep it={byAx[cur]} state="current" />
            : axes.map((ax, i) => (
              <AxisStep key={ax} it={byAx[ax]} state={i < step ? 'past' : i === step ? 'current' : 'future'} onClick={() => setStep(i)} />
            ))}
          {(!mobile || done) && <div style={{
            marginTop: 4, padding: '10px 12px', borderRadius: 10, border: `1px solid ${done ? 'var(--brand)' : 'var(--line-soft)'}`,
            display: 'flex', alignItems: 'center', gap: 10, opacity: done ? 1 : 0.45, transition: 'opacity .25s',
          }}>
            <span style={{ fontSize: 12.5, color: 'var(--ink-300)', flex: 1 }}>
              Общая оценка Q: среднее по измеренным осям{done && axes.some((a) => t.scores[a] == null) ? ', оси с N/A в среднее не входят' : ''}
            </span>
            <span style={{ ...mono, fontSize: 20, fontWeight: 700, color: 'var(--ink-100)' }}>{done ? t.scores.Q : '?'}</span>
          </div>}
          <div className="method-demo-nav">
            <button onClick={() => setStep((s) => Math.max(0, s - 1))} disabled={step === 0} style={btn(false, step === 0)}>Назад</button>
            {done
              ? <button onClick={() => pick((ci + 1) % CASES.length)} style={btn(true)}>Следующий случай</button>
              : <button onClick={() => setStep((s) => s + 1)} style={btn(true)}>{step === axes.length - 1 ? 'Итог' : 'Дальше'}</button>}
          </div>
        </div>
      </div>

      {mobile && <div className="method-demo-source-mobile" data-expanded={codeOpen}>
        <div className="method-demo-code-heading">
          <strong>Код ответа модели</strong>
          <button type="button" aria-expanded={codeOpen} aria-controls={codeId} onClick={() => setCodeOpen(!codeOpen)}>
            {codeOpen ? 'Свернуть' : 'Показать целиком'}
          </button>
        </div>
        <div id={codeId}>{code}</div>
      </div>}
      {!done && (cur === 'M'
        ? <details key={key} className="method-demo-test-panel">
            <summary>Тесты и лог прогона
              {t.diag.tests?.total > 0 && <span>Пройдено {t.diag.tests.passed} из {t.diag.tests.total}</span>}
            </summary>
            {stepConsole}
          </details>
        : stepConsole)}
    </div>
  );
}

const btn = (primary, disabled) => ({
  font: 'inherit', fontSize: 13, fontWeight: 600, padding: '8px 14px', borderRadius: 8,
  cursor: disabled ? 'default' : 'pointer', opacity: disabled ? 0.4 : 1,
  border: primary ? '1px solid var(--brand)' : '1px solid var(--line)',
  background: primary ? 'var(--brand)' : 'transparent',
  color: primary ? 'var(--brand-ink, #fff)' : 'var(--ink-200)',
});
