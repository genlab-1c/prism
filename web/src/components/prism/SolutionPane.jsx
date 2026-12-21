import React from 'react';
import { VendorLogo } from './VendorLogo.jsx';
import { Tag } from '../core/Tag.jsx';
import { GenParams, ScoreBreakdown, CodeTab, CodeView, PerfChart, MetaItem } from './ModelPanels.jsx';
import { ConfigView } from './ConfigView.jsx';
import { TestCases } from './TestCases.jsx';
import { ScoreVector } from './ScoreVector.jsx';
import { fmtRub } from '../../lib/insights.js';
import { useIsMobile } from '../../lib/useMediaQuery.js';

// исход задачи → подпись и цвет (как в воронке)
const OUTCOME = {
  solved: ['решено', 'var(--axis-o)'],
  wrong: ['неверный ответ', '#d8b13e'],
  runtime: ['ошибка выполнения', '#dd7a3b'],
  compile: ['не компилируется', 'var(--danger)'],
  unknown: ['—', 'var(--ink-400)'],
  token_limit: ['лимит ответа', 'var(--axis-p)'],
  refused: ['отказ', 'var(--axis-p)'],
};
const outcomeColor = (o) => (OUTCOME[o] || OUTCOME.unknown)[1];

export function TaskItem({ t, active, onClick, marks }) {
  const [hover, setHover] = React.useState(false);
  return (
    <button aria-pressed={active} title={marks ? t.taskName : undefined} onClick={onClick} onMouseEnter={() => setHover(true)} onMouseLeave={() => setHover(false)}
      style={{
        display: 'grid', gridTemplateColumns: marks ? 'auto minmax(38px,max-content) minmax(0,1fr) auto' : '8px 40px 1fr auto', gap: 9, alignItems: 'center', width: '100%',
        textAlign: 'left', cursor: 'pointer', border: 'none', borderLeft: `2px solid ${active ? 'var(--brand)' : 'transparent'}`,
        background: active ? 'var(--surface-raised)' : (hover ? 'var(--hover-overlay)' : 'transparent'),
        padding: '9px 12px', transition: 'background var(--dur-fast) var(--ease)',
      }}>
      {marks ?? <span title={(OUTCOME[t.diag?.outcome] || OUTCOME.unknown)[0]} style={{ width: 8, height: 8, borderRadius: '50%', background: outcomeColor(t.diag?.outcome) }} />}
      <Tag color={t.category === 'B' ? 'p' : 'neutral'}>{t.taskId}</Tag>
      <span style={{ fontSize: 12.5, color: active ? 'var(--ink-100)' : 'var(--ink-300)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{t.taskName}</span>
      <span style={{ fontFamily: 'var(--font-mono)', fontVariantNumeric: 'tabular-nums', fontSize: 12.5, fontWeight: 600, color: t.empty ? 'var(--ink-400)' : 'var(--ink-200)' }}>{t.scores.Q != null ? t.scores.Q.toFixed(marks ? 2 : 1) : '—'}</span>
    </button>
  );
}

const fmtTokens = (n) => (n == null ? '—' : n < 1000 ? `${n}` : `${(n / 1000).toFixed(1)}k`);
const fmtTime = (t) => (t == null ? '—' : `${t.toFixed(1)}с`);
const fmtCost = fmtRub; // стоимость показываем в рублях
const Sep = () => <span style={{ color: 'var(--line)' }}>·</span>;

export function CodePane({ task, info = {}, selector, children }) {
  const isMobile = useIsMobile();
  const [tab, setTab] = React.useState('code');
  const [focus, setFocus] = React.useState(null); // строка, к которой прокрутить по клику на ошибку
  const goToLine = (n) => { setTab('code'); setFocus((f) => ({ line: n, seq: (f?.seq || 0) + 1 })); };
  if (!task) return null;
  const d = task.diag || {};
  const [label, color] = OUTCOME[d.outcome] || OUTCOME.unknown;
  const tests = d.tests || {};
  const gm = task.meta || {};

  return (
    <div style={{ background: 'var(--surface)', border: '1px solid var(--line)', borderRadius: 'var(--radius-lg)', overflow: 'hidden' }}>
      {/* шапка задачи */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '12px 16px', borderBottom: '1px solid var(--line)', flexWrap: 'wrap' }}>
        <Tag color={task.category === 'B' ? 'p' : 'neutral'}>{task.taskId}</Tag>
        <span style={{ fontSize: 13.5, fontWeight: 600, color: 'var(--ink-100)', flex: isMobile ? 1 : 'none', minWidth: 0 }}>{task.taskName}</span>
        <div style={{ marginLeft: isMobile ? 0 : 'auto', flexBasis: isMobile ? '100%' : 'auto', marginTop: isMobile ? 4 : 0 }}>
          <ScoreVector scores={task.scores} precision={selector ? 2 : 1} layout="compact" axes={task.category === 'A' ? ['S', 'M', 'O'] : ['S', 'M', 'O', 'P']} style={isMobile ? { justifyContent: 'center', gap: 34, width: '100%' } : undefined} />
        </div>
      </div>

      {selector}
      {/* исход + тесты + метаданные генерации */}
      {isMobile ? (
        // мобила: одна плотная строка вместо пяти «лейбл над значением» (они разъезжались в 3 строки)
        <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '6px 16px', padding: '10px 14px', borderBottom: '1px solid var(--line)', fontFamily: 'var(--font-mono)', fontVariantNumeric: 'tabular-nums', fontSize: 12 }}>
          <span style={{ color, fontWeight: 700, display: 'inline-flex', alignItems: 'center', gap: 5 }}><span style={{ width: 8, height: 8, borderRadius: '50%', background: color }} />{label}</span>
          {tests.total != null && <span style={{ color: 'var(--ink-400)' }}>тесты <b style={{ color: tests.passed === tests.total ? 'var(--axis-o)' : 'var(--ink-100)' }}>{tests.passed}/{tests.total}</b></span>}
          <span style={{ color: 'var(--ink-400)' }}>токенов <b style={{ color: 'var(--ink-100)' }}>{fmtTokens(gm.tokens)}</b></span>
          <span style={{ color: 'var(--ink-400)' }}>время <b style={{ color: 'var(--ink-100)' }}>{fmtTime(gm.time)}</b></span>
          <span style={{ color: 'var(--ink-400)' }}>цена <b style={{ color: 'var(--ink-100)' }}>{gm.costLabel ?? fmtCost(gm.cost)}</b></span>
          {task.category === 'B' && gm.contextLoaded && <span style={{ color: 'var(--ink-400)' }}>база <b style={{ color: 'var(--axis-p)' }}>{(gm.contextObjects || []).length} об.</b></span>}
        </div>
      ) : (
        <div className={selector ? 'md-meta' : undefined} style={selector ? undefined : { display: 'flex', alignItems: 'flex-start', gap: 24, padding: '11px 16px', borderBottom: '1px solid var(--line)', flexWrap: 'wrap' }}>
          <MetaItem label="исход">
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, color, fontWeight: 700 }}><span style={{ width: 8, height: 8, borderRadius: '50%', background: color }} />{label}</span>
          </MetaItem>
          {tests.total != null && (
            <MetaItem label="скрытые тесты">
              <span style={{ color: tests.passed === tests.total ? 'var(--axis-o)' : 'var(--ink-100)', fontWeight: 700 }}>{tests.passed} / {tests.total}</span>
              <span style={{ color: 'var(--ink-400)', marginLeft: 6 }}>пройдено</span>
            </MetaItem>
          )}
          <MetaItem label="токенов">
            <span style={{ color: 'var(--ink-100)', fontWeight: 700 }}>{fmtTokens(gm.tokens)}</span>
            {!selector && gm.tokensOut ? <span style={{ color: 'var(--ink-400)', marginLeft: 6 }}>вход {fmtTokens(Math.max(0, (gm.tokens || 0) - (gm.tokensOut || 0)))} · выход {fmtTokens(gm.tokensOut)}</span> : null}
          </MetaItem>
          <MetaItem label="время"><span style={{ color: 'var(--ink-100)', fontWeight: 700 }}>{fmtTime(gm.time)}</span> <span style={{ color: 'var(--ink-400)' }}>{selector ? 'с поиском' : 'на ответ'}</span></MetaItem>
          <MetaItem label={selector ? "цена с поиском" : "цена ответа"}><span style={{ color: 'var(--ink-100)', fontWeight: 700 }}>{gm.costLabel ?? fmtCost(gm.cost)}</span></MetaItem>
          {!selector && task.category === 'B' && (
            <MetaItem label="контекст базы">
              {gm.contextLoaded
                ? <><span style={{ color: 'var(--axis-p)', fontWeight: 700 }}>{(gm.contextObjects || []).length} об.</span><span style={{ color: 'var(--ink-400)', marginLeft: 6 }}>подтянула модель</span></>
                : <span style={{ color: 'var(--ink-400)', fontWeight: 600 }}>не запрашивался</span>}
            </MetaItem>
          )}
        </div>
      )}

      {/* Условия генерации. Без них числа выше нечем поверить: ответ под потолком 4096 и
          ответ под 65536 получены в разных условиях, кэш и рассуждение объясняют цену и
          время, а дата отвечает на вопрос «когда это вообще мерили». */}
      {!selector && <GenParams meta={gm} />}

      {/* разбор оценки — по каждой оси, за что балл */}
      <ScoreBreakdown items={task.breakdown} />

      <ErrorTrace errors={d.errors} goToLine={goToLine} />

      {children ?? <>
      {/* вкладки: код модели · условие задачи · скрытые тесты (на мобиле — горизонтальный скролл, до 5 не влезают) */}
      <div style={{ display: 'flex', alignItems: 'center', padding: isMobile ? '0 12px' : '0 16px', borderBottom: '1px solid var(--line)', overflowX: isMobile ? 'auto' : 'visible', scrollbarWidth: 'none' }}>
        <CodeTab label="Код модели" active={tab === 'code'} onClick={() => setTab('code')} />
        <CodeTab label="Условие" active={tab === 'prompt'} onClick={() => setTab('prompt')} />
        <CodeTab label="Тесты" active={tab === 'tests'} onClick={() => setTab('tests')} />
        {task.perf && <CodeTab label="Нагрузка" active={tab === 'perf'} onClick={() => setTab('perf')} />}
        {info.config && <CodeTab label="База 1С" active={tab === 'base'} onClick={() => setTab('base')} />}
      </div>

      {tab === 'perf' && task.perf && <PerfChart perf={task.perf} />}

      {tab === 'code' && (task.empty
        ? <div style={{ padding: '28px 16px', textAlign: 'center', fontFamily: 'var(--font-mono)', fontSize: 12.5, color: 'var(--ink-400)' }}>модель не вернула код по этой задаче</div>
        : <CodeView html={task.codeHtml} errorLines={task.errorLines} focus={focus} />)}

      {tab === 'prompt' && (
        <div style={{ padding: '16px' }}>
          {info.signature && (
            <div style={{ margin: '0 0 14px' }}>
              <div className="prism-eyebrow" style={{ marginBottom: 5 }}>сигнатура функции</div>
              <pre style={{ margin: 0, padding: '10px 12px', background: 'var(--surface-sunken)', border: '1px solid var(--line)', borderRadius: 'var(--radius-sm)', fontFamily: 'var(--font-mono)', fontSize: 12, color: 'var(--ink-200)', overflowX: 'auto', whiteSpace: 'pre' }}>{info.signature}</pre>
            </div>
          )}
          <p style={{ margin: 0, fontSize: 14, lineHeight: 1.6, color: 'var(--ink-200)', whiteSpace: 'pre-wrap' }}>{info.prompt || 'условие недоступно'}</p>
        </div>
      )}

      {tab === 'tests' && (info.tests
        ? <TestCases cases={info.tests} failed={d.failedIdx || []} passed={tests.passed} total={tests.total} />
        : info.testsHtml
          ? <div className="code-pane" dangerouslySetInnerHTML={{ __html: info.testsHtml }} />
          : <div style={{ padding: '28px 16px', textAlign: 'center', fontFamily: 'var(--font-mono)', fontSize: 12.5, color: 'var(--ink-400)' }}>тесты не найдены</div>)}

      {tab === 'base' && (
        <div>
          {/* что модель подтянула из синтетической базы (агентный контекст) */}
          <div style={{ padding: '12px 16px', borderBottom: '1px solid var(--line)' }}>
            <div className="prism-eyebrow" style={{ marginBottom: 8 }}>что модель подтянула из базы</div>
            {gm.contextObjects?.length
              ? <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>{gm.contextObjects.map((o, i) => <Tag key={i} color="p">{o}</Tag>)}</div>
              : <span style={{ fontFamily: 'var(--font-mono)', fontSize: 12, color: 'var(--ink-400)' }}>контекст пуст — модель не запрашивала метаданные базы</span>}
          </div>
          {/* объекты синтетической конфигурации 1С — карточками */}
          <ConfigView config={info.config} />
        </div>
      )}
      </>}
    </div>
  );
}

// шапка колонки сравнения: какая модель + кнопка убрать
export function PaneHead({ name, vendor, onClose }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 8 }}>
      <VendorLogo vendor={vendor} name={name} size={26} />
      <span style={{ fontFamily: 'var(--font-mono)', fontSize: 13, fontWeight: 600, color: 'var(--ink-100)', flex: 1, minWidth: 0, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{name}</span>
      {onClose && <button onClick={onClose} title="убрать сравнение" style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--ink-400)', fontFamily: 'var(--font-mono)', fontSize: 16, lineHeight: 1, padding: 2 }}>×</button>}
    </div>
  );
}

// мобила: кастомная выпадашка задач — триггер выглядит как select, но ОТКРЫТЫЙ список
// стилизован (нативный оверлей уродлив: обрезает имена, не в палитре). Переиспользуем TaskItem.
export function MobileTaskPicker({ gen, groups, sel, setSel, current }) {
  const [open, setOpen] = React.useState(false);
  return (
    <div style={{ position: 'relative' }}>
      <button aria-expanded={open} onClick={() => setOpen((o) => !o)}
        style={{ width: '100%', display: 'flex', alignItems: 'center', gap: 9, padding: '10px 12px', cursor: 'pointer', textAlign: 'left',
          background: 'var(--surface-sunken)', border: `1px solid ${open ? 'var(--brand)' : 'var(--line)'}`, borderRadius: 'var(--radius-sm)' }}>
        {current && (current.marks ?? <span style={{ width: 8, height: 8, borderRadius: '50%', flex: 'none', background: outcomeColor(current.diag?.outcome) }} />)}
        <span style={{ flex: 1, minWidth: 0, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', fontSize: 13, color: 'var(--ink-100)' }}>
          {current ? <><b style={{ fontFamily: 'var(--font-mono)', fontWeight: 700, color: 'var(--ink-300)' }}>{current.taskId}</b> · {current.taskName}</> : 'выбери задачу'}
        </span>
        <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--ink-400)', flex: 'none', transform: open ? 'rotate(180deg)' : 'none', transition: 'transform var(--dur-fast) var(--ease)' }}>▾</span>
      </button>
      {open && (
        <>
          <div onClick={() => setOpen(false)} style={{ position: 'fixed', inset: 0, zIndex: 19 }} />
          <div style={{ position: 'absolute', top: 'calc(100% + 4px)', left: 0, right: 0, zIndex: 20, maxHeight: 340, overflowY: 'auto',
            background: 'var(--surface)', border: '1px solid var(--line)', borderRadius: 'var(--radius-lg)', boxShadow: '0 12px 32px rgba(0,0,0,0.4)' }}>
            {groups.map(([cat, label]) => {
              const items = gen.tasks.filter((t) => t.category === cat);
              if (!items.length) return null;
              return (
                <div key={cat}>
                  <div className="prism-eyebrow" style={{ padding: '9px 12px 5px', borderBottom: '1px solid var(--line)', background: 'var(--surface-sunken)', position: 'sticky', top: 0, zIndex: 1 }}>{label}</div>
                  {items.map((t) => <TaskItem key={t.taskId} t={t} marks={t.marks} active={t.taskId === sel} onClick={() => { setSel(t.taskId); setOpen(false); }} />)}
                </div>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
}

export function ErrorTrace({errors,goToLine}) {
  if (!errors?.length) return null;
  return (
        <div style={{ padding: '12px 16px', borderBottom: '1px solid var(--line)', background: 'var(--surface-sunken)' }}>
          <div className="prism-eyebrow" style={{ marginBottom: 8, color: 'var(--danger)' }}>что и где упало</div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 7 }}>
            {errors.map((e, i) => {
              const lm = String(e.message ?? e).match(/строка\s+(\d+)/);
              const ln = e.line ?? (lm ? Number(lm[1]) : null);
              return (
                <div key={i} role={ln ? 'button' : undefined} tabIndex={ln ? 0 : undefined}
                  onKeyDown={event=>{if(ln && ['Enter',' '].includes(event.key)){event.preventDefault();goToLine(ln);}}}
                  onClick={ln ? () => goToLine(ln) : undefined} title={ln ? 'показать строку в коде' : undefined}
                  style={{ fontFamily: 'var(--font-mono)', fontSize: 11.5, lineHeight: 1.5, color: 'var(--ink-200)', background: 'var(--danger-soft)', borderLeft: '2px solid var(--danger)', borderRadius: '0 var(--radius-xs) var(--radius-xs) 0', padding: '7px 10px', whiteSpace: 'pre-wrap', wordBreak: 'break-word', cursor: ln ? 'pointer' : 'default' }}>
                  {e.message ?? e}{e.tests?.length ? ' · тесты ' + e.tests.join(', ') : ''}{ln ? <span style={{ color: 'var(--ink-400)' }}>  → к строке {ln}</span> : null}
                </div>
              );
            })}
          </div>
        </div>
  );
}
