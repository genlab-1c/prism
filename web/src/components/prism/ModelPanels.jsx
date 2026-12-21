import React from 'react';
import { trialOutcomes } from '../../lib/trialMap.js';
import { Hint } from '../chrome/Hint.jsx';
import { ScoreBar } from './ScoreBar.jsx';
import { useIsMobile } from '../../lib/useMediaQuery.js';

// Разбор оценки: по каждой оси — балл, человеческая причина, метрика, за что списано.
const AXC = {
  S: ['var(--axis-s)', 'var(--axis-s-soft)'], M: ['var(--axis-m)', 'var(--axis-m-soft)'],
  O: ['var(--axis-o)', 'var(--axis-o-soft)'], P: ['var(--axis-p)', 'var(--axis-p-soft)'],
};
// человеческие названия осей — рядом с буквой, чтобы карточка читалась без знания SMOP
const AXIS_NAME = { S: 'синтаксис', M: 'логика', O: 'оптимальность', P: 'платформа 1С' };

// одна воронка исходов модели по категории: доля решённых + полоса + расшифровка + частая поломка
export function FunnelPanel({ title, sub, funnel, flat=false }) {
  const isMobile = useIsMobile();
  if (!funnel?.n) return null;
  const f = funnel;
  const buckets = Object.entries(trialOutcomes)
    .filter(([key,[label]])=> !['token_limit','refused'].includes(key) || f.buckets[label])
    .map(([,entry])=>entry);
  const share = (f.buckets['решено'] || 0) / f.n * 100;
  const pct = flat ? share : Math.round(share);
  return (
    <div id={flat ? "trials" : undefined} className={flat ? "md-flat" : undefined} style={flat ? undefined : { flex: 1, minWidth: isMobile ? 0 : 300, background: 'var(--surface)', border: '1px solid var(--line)', borderRadius: 'var(--radius-lg)', padding: isMobile ? 15 : 20 }}>
      <div style={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: 10, marginBottom: 12 }}>
        <div style={{ minWidth: 0 }}>
          {flat ? <><h2>{title}</h2><p>{sub}</p></> : <><div style={{ fontSize: 14, fontWeight: 600, color: 'var(--ink-100)' }}>{title}</div>
          <div style={{ fontSize: 12, color: 'var(--ink-400)', marginTop: 2 }}>{sub}</div></>}
        </div>
        <div style={{ textAlign: 'right', flex: 'none' }}>
          <span style={{ fontFamily: 'var(--font-mono)', fontVariantNumeric: 'tabular-nums', fontSize: 22, fontWeight: 700, color: pct >= 70 ? 'var(--axis-o)' : pct >= 40 ? 'var(--warn)' : 'var(--danger)' }}>{flat ? pct.toLocaleString('ru-RU',{maximumFractionDigits:1}) : pct}%</span>
          <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--ink-400)', marginLeft: 5 }}>решено</span>
        </div>
      </div>
      <div style={{ display: 'flex', width: '100%', height: 16, borderRadius: 'var(--radius-pill)', overflow: 'hidden', background: 'var(--track-bg)', border: '1px solid var(--line)' }}>
        {buckets.map(([k,c])=>{
          const count=f.buckets[k];
          if (!count) return null;
          const style={width:count/f.n*100+'%',background:c};
          const text=k+' · '+count+' из '+f.n;
          return flat ? <Hint key={k} text={text} style={style}/> : <div key={k} title={text} style={style}/>;
        })}
      </div>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '7px 14px', marginTop: 12 }}>
        {buckets.map(([k, c]) => {
          const cnt = f.buckets[k] || 0;
          return (
            <span key={k} style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontFamily: 'var(--font-mono)', fontSize: flat ? 13 : 11.5, color: cnt ? 'var(--ink-300)' : 'var(--ink-400)' }}>
              <span style={{ width: 9, height: 9, borderRadius: 3, background: c, opacity: cnt ? 1 : 0.4 }} />{k} <b style={{ color: cnt ? 'var(--ink-100)' : 'var(--ink-400)' }}>{cnt}</b>
            </span>
          );
        })}
      </div>
      {f.cause && (
        <div style={{ marginTop: 12, paddingTop: 12, borderTop: '1px solid var(--line-soft, var(--line))', fontFamily: 'var(--font-mono)', fontSize: 11.5, color: 'var(--ink-400)' }}>
          частая поломка: <b style={{ color: 'var(--ink-200)' }}>{f.cause[0]}</b> ×{f.cause[1]}
        </div>
      )}
    </div>
  );
}

// профиль навыков модели по категории: балл на каждый вид задач (тег) — полосы, где сильна / проседает
export function SkillPanel({ title, sub, profile, cols, labels, axis, flat=false }) {
  const isMobile = useIsMobile();
  if (!profile || !cols?.length) return null;
  const rows = cols.map((c) => ({ key: c, label: labels[c] || c, v: profile[c]?.value ?? null })).filter((r) => r.v != null);
  if (!rows.length) return null;
  const col = axis === 'A' ? 'var(--axis-m)' : 'var(--axis-p)';
  return (
    <div id={flat ? "skills" : undefined} className={flat ? "md-flat" : undefined} style={flat ? undefined : { flex: 1, minWidth: isMobile ? 0 : 300, background: 'var(--surface)', border: '1px solid var(--line)', borderRadius: 'var(--radius-lg)', padding: isMobile ? 15 : 20 }}>
      {flat ? <><h2>{title}</h2><p>{sub}</p></> : <><div style={{ fontSize: 14, fontWeight: 600, color: 'var(--ink-100)' }}>{title}</div>
      <div style={{ fontSize: 12, color: 'var(--ink-400)', marginTop: 2, marginBottom: 14 }}>{sub}</div></>}
      <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
        {rows.map((r) => (
          <div key={r.key} style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <span className={flat ? "md-skill-name" : undefined} style={flat ? undefined : { width: isMobile ? 108 : 132, flex: 'none', fontSize: 12, color: 'var(--ink-300)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{r.label}</span>
            <div style={{ flex: 1, height: 7, borderRadius: 'var(--radius-pill)', background: 'var(--track-bg)', overflow: 'hidden' }}>
              <div style={{ width: `${(r.v / 10) * 100}%`, height: '100%', background: col, borderRadius: 'var(--radius-pill)' }} />
            </div>
            {!flat && profile[r.key].total!=null && <Hint focusable text={r.label+' · задач с измерением — '+profile[r.key].n+' из '+profile[r.key].total}>
              <small>{profile[r.key].n}/{profile[r.key].total}</small>
            </Hint>}
            {flat && <span className="md-skill-count">{profile[r.key].n}/{profile[r.key].total} задач</span>}
            <span style={{ width: 34, flex: 'none', textAlign: 'right', fontFamily: 'var(--font-mono)', fontVariantNumeric: 'tabular-nums', fontSize: flat ? 14 : 12.5, fontWeight: 600, color: 'var(--ink-100)' }}>{r.v.toFixed(1)}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
function DeltaPill({ tag, score }) {
  let label = 'полный балл', color = 'var(--axis-o)', bg = 'var(--axis-o-soft)', bd = 'none';
  if (tag === 'warn') { label = 'частично'; color = 'var(--axis-p)'; bg = 'var(--axis-p-soft)'; }
  else if (tag === 'na') { label = 'не измерено'; color = 'var(--ink-400)'; bg = 'var(--surface-sunken)'; bd = '1px solid var(--line)'; }
  else if (tag === 'minus') { label = `−${Math.round((10 - (score ?? 0)) * 10) / 10}`; color = 'var(--danger)'; bg = 'var(--danger-soft)'; }
  return <span style={{ fontFamily: 'var(--font-mono)', fontSize: 10.5, fontWeight: 600, padding: '3px 9px', borderRadius: 999, color, background: bg, border: bd, whiteSpace: 'nowrap' }}>{label}</span>;
}
const fmtDateTime = (s) => {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(String(s || ''));
  if (!m) return null;
  const MONTHS = ['янв', 'фев', 'мар', 'апр', 'мая', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек'];
  return `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]} ${m[1]}, ${m[4]}:${m[5]}`;
};
export function GenParams({ meta = {} }) {
  const bits = [];
  // Дата и время генерации. У свежих прогонов их пишет сам харнесс, у старых записей они
  // восстановлены по истории репозитория: время коммита, который первым принёс этот ответ
  // (ключ — модель, задача и хеш ответа). Проверено по журналу: расхождений нет.
  const when = fmtDateTime(meta.generatedAt);
  if (when) bits.push(['сгенерировано', when]);
  if (meta.maxTokens != null) bits.push(['потолок вывода', `${meta.maxTokens} токенов`]);
  if (meta.temperature != null) bits.push(['температура', String(meta.temperature)]);
  if (meta.tokensReasoning) bits.push(['рассуждение', `${meta.tokensReasoning} токенов${meta.reasoningEffort ? ` · ${meta.reasoningEffort}` : ''}`]);
  else if (meta.reasoningEffort) bits.push(['рассуждение', meta.reasoningEffort]);
  if (meta.tokensCached) bits.push(['из кэша', `${meta.tokensCached} токенов входа`]);
  if (meta.tokensCacheWrite) bits.push(['записано в кэш', `${meta.tokensCacheWrite} токенов`]);
  if (meta.finishReason) bits.push(['финиш', meta.finishReason === 'length' ? 'достигнут лимит ответа' : meta.finishReason]);
  if (meta.seed != null) bits.push(['seed', String(meta.seed)]);
  if (meta.responseHash) bits.push(['хеш ответа', meta.responseHash]);
  if (!bits.length) return null;
  return (
    <div style={{ padding: '9px 16px', borderBottom: '1px solid var(--line)', background: 'var(--surface-sunken)',
      display: 'flex', flexWrap: 'wrap', gap: '5px 18px', fontFamily: 'var(--font-mono)', fontSize: 11.5 }}>
      {bits.map(([k, v]) => (
        <span key={k} style={{ color: 'var(--ink-400)' }}>{k} <b style={{ color: 'var(--ink-200)', fontWeight: 600 }}>{v}</b></span>
      ))}
    </div>
  );
}
export function ScoreBreakdown({ items = [] }) {
  const isMobile = useIsMobile();
  if (!items.length) return null;
  return (
    <div style={{ padding: isMobile ? '11px 14px' : '13px 16px', borderBottom: '1px solid var(--line)' }}>
      <div className="prism-eyebrow" style={{ marginBottom: 4 }}>разбор оценки · за что балл</div>
      {items.map((it) => {
        const na = it.score == null, [c] = AXC[it.ax] || [];
        const scColor = na ? 'var(--ink-400)' : it.tag === 'full' ? 'var(--axis-o)' : it.tag === 'minus' ? 'var(--danger)' : 'var(--ink-100)';
        return (
          <div key={it.ax} style={{ display: 'grid', gridTemplateColumns: isMobile ? 'auto 1fr' : '54px 1fr auto', gap: isMobile ? 11 : 14, alignItems: 'center', padding: isMobile ? '9px 0' : '11px 0', borderTop: '1px solid var(--line-soft)' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 9 }}>
              <span style={{ width: 22, height: 22, borderRadius: 6, background: AXC[it.ax]?.[1], color: c, display: 'inline-flex', alignItems: 'center', justifyContent: 'center', fontFamily: 'var(--font-mono)', fontWeight: 700, fontSize: 11.5 }}>{it.ax}</span>
              <span style={{ fontFamily: 'var(--font-mono)', fontVariantNumeric: 'tabular-nums', fontSize: 15.5, fontWeight: 600, color: scColor }}>{na ? '—' : it.score}</span>
            </div>
            <div style={{ minWidth: 0 }}>
              <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--ink-100)', lineHeight: 1.3 }}>{it.head}</div>
              <div style={{ fontSize: 12, color: 'var(--ink-300)', marginTop: 2, lineHeight: 1.4 }}>{it.metric}</div>
            </div>
            {!isMobile && <DeltaPill tag={it.tag} score={it.score} />}
          </div>
        );
      })}
    </div>
  );
}

export function CategoryPanel({ title, sub, q, scores, axisOrder, compact }) {
  if (!scores) return null;
  return (
    <div style={{ flex: 1, minWidth: compact ? 0 : 300, background: 'var(--surface)', border: '1px solid var(--line)', borderRadius: 'var(--radius-lg)', padding: compact ? 15 : 22 }}>
      <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 12, marginBottom: compact ? 14 : 18 }}>
        <div style={{ minWidth: 0 }}>
          <div style={{ fontSize: compact ? 14 : 15, fontWeight: 600, color: 'var(--ink-100)' }}>{title}</div>
          <div style={{ fontSize: 12, color: 'var(--ink-400)', marginTop: 2 }}>{sub}</div>
        </div>
        {/* итоговый балл — крупно и с явной подписью «/ 10 · итоговый балл Q», не голое число */}
        <div style={{ textAlign: 'right', flex: 'none' }}>
          <div style={{ display: 'flex', alignItems: 'baseline', gap: 3, justifyContent: 'flex-end' }}>
            <span style={{ fontFamily: 'var(--font-mono)', fontVariantNumeric: 'tabular-nums', fontWeight: 700, fontSize: compact ? 32 : 40, lineHeight: 1, letterSpacing: '-0.02em', color: 'var(--ink-100)' }}>{(q ?? 0).toFixed(2)}</span>
            <span style={{ fontFamily: 'var(--font-mono)', fontSize: 13, color: 'var(--ink-400)' }}>/ 10</span>
          </div>
          <div style={{ fontSize: 10.5, letterSpacing: '0.05em', textTransform: 'uppercase', color: 'var(--ink-400)', fontWeight: 600, marginTop: 3 }}>итоговый балл Q</div>
          {/* Охват рядом с Q: балл усредняет только измеренные оси, поэтому без охвата два
              таких числа несопоставимы (metrics/smop.yaml, quality_score.coverage_required). */}
          {scores.axesDone != null && scores.axesTotal && scores.axesDone < scores.axesTotal && (
            <div title="остальные проверки не состоялись и в среднее не вошли"
              style={{ fontFamily: 'var(--font-mono)', fontSize: 10.5, color: 'var(--ink-400)', marginTop: 4, whiteSpace: 'nowrap' }}>
              измерено {scores.axesDone} из {scores.axesTotal} осей
            </div>
          )}
        </div>
      </div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: compact ? 11 : 13 }}>
        {axisOrder.map((a) => {
          const [c, soft] = AXC[a] || [];
          const v = scores[a];
          return (
            <div key={a} style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              <span style={{ display: 'flex', alignItems: 'center', gap: 7, width: compact ? 106 : 130, flex: 'none' }}>
                <span style={{ width: 20, height: 20, flex: 'none', borderRadius: 5, background: soft, color: c, display: 'inline-flex', alignItems: 'center', justifyContent: 'center', fontFamily: 'var(--font-mono)', fontWeight: 700, fontSize: 11 }}>{a}</span>
                <span style={{ fontSize: 12, color: 'var(--ink-300)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{AXIS_NAME[a]}</span>
              </span>
              {v == null
                ? <span style={{ flex: 1, textAlign: 'right', fontFamily: 'var(--font-mono)', fontSize: 12, color: 'var(--ink-400)' }}>не измерено</span>
                : <ScoreBar axis={a} value={v} showLetter={false} style={{ flex: 1 }} />}
            </div>
          );
        })}
      </div>
    </div>
  );
}

export function CodeTab({ label, active, onClick }) {
  return (
    <button aria-pressed={active} onClick={onClick} style={{ flex: 'none', whiteSpace: 'nowrap', background: 'none', border: 'none', cursor: 'pointer', padding: '11px 4px', marginRight: 18, borderBottom: `2px solid ${active ? 'var(--brand)' : 'transparent'}`, fontFamily: 'var(--font-mono)', fontSize: 12.5, fontWeight: active ? 600 : 500, color: active ? 'var(--ink-100)' : 'var(--ink-400)' }}>{label}</button>
  );
}

// Панель кода: номера строк (в CSS), подсветка строк ошибок + прокрутка к строке.
// focus={line, seq} — клик по конкретной ошибке; seq меняется на каждый клик, чтобы повтор срабатывал.
export function CodeView({ html, errorLines = [], focus = null }) {
  const ref = React.useRef(null);
  const scrollToLine = (root, ln) => { // прокрутка ВНУТРИ панели (overflow auto) — страницу не двигаем
    const top = ln.getBoundingClientRect().top - root.getBoundingClientRect().top + root.scrollTop;
    root.scrollTop = Math.max(0, top - root.clientHeight / 2);
  };
  React.useEffect(() => { // новый код → пометить строки ошибок; авто-скролл к первой (если нет явного клика)
    const root = ref.current;
    if (!root) return;
    const lines = root.querySelectorAll('.line');
    let first = null;
    for (const n of errorLines) {
      const ln = lines[n - 1];
      if (ln) { ln.classList.add('code-error-line'); if (!first) first = ln; }
    }
    if (first && !focus) scrollToLine(root, first);
  }, [html]);
  React.useEffect(() => { // клик по ошибке → прокрутить к её строке + короткая вспышка
    const root = ref.current;
    if (!root || !focus) return;
    const ln = root.querySelectorAll('.line')[focus.line - 1];
    if (!ln) return;
    scrollToLine(root, ln);
    ln.classList.add('code-focus-line');
    const t = setTimeout(() => ln.classList.remove('code-focus-line'), 1300);
    return () => clearTimeout(t);
  }, [focus, html]);
  return <div className="code-pane" ref={ref} dangerouslySetInnerHTML={{ __html: html }} />;
}

// метаданные генерации: подпись сверху, значение снизу (читаемее, чем «1.0k ток · 4.9с»)
export function MetaItem({ label, children }) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 3, lineHeight: 1.2 }}>
      <span style={{ fontFamily: 'var(--font-mono)', fontSize: 9.5, fontWeight: 700, letterSpacing: '0.05em', textTransform: 'uppercase', color: 'var(--ink-400)' }}>{label}</span>
      <span style={{ fontFamily: 'var(--font-mono)', fontVariantNumeric: 'tabular-nums', fontSize: 12.5 }}>{children}</span>
    </div>
  );
}

// нагрузочный тест: как растёт «стоимость» решения с размером входа/базы — график + человеческое пояснение
export function PerfChart({ perf, chartOnly = false }) {
  const { sizes, series, growth, pOpt, growthF, pOptF, unit, xlabel } = perf;
  const isB = unit.indexOf('СУБД') >= 0;            // B — обращения к СУБД; A — операции
  const grow = series.length >= 2 && series[0] ? series[series.length - 1] / series[0] : null; // во сколько раз выросло
  const sizeMult = sizes.length >= 2 && sizes[0] ? Math.round(sizes[sizes.length - 1] / sizes[0]) : null;
  const good = pOpt == null ? growth <= 0.2 : growth - pOpt <= 0.2; // близко к оптимуму (у A он может быть не плоским)
  const color = good ? 'var(--axis-o)' : 'var(--danger)';
  const W = 560, H = 168, M = { l: 46, r: 22, t: 26, b: 36 };
  const pw = W - M.l - M.r, ph = H - M.t - M.b;
  const xmin = Math.min(...sizes), xmax = Math.max(...sizes);
  // Шкала с запасом сверху. Без него верхняя точка ложится ровно на край рамки, её подпись
  // уходит за пределы картинки, а у плоского ряда (числа не растут — это лучший исход)
  // вся линия прилипает к верху, и под ней остаётся пустое поле во весь график.
  const fmtCompact = (v) => (v >= 10000 ? `${Math.round(v / 1000)}к` : v >= 1000 ? `${(v / 1000).toFixed(1)}к` : String(Math.round(v)));
  const yhi = Math.max(...series, 1), ylo = Math.min(...series);
  const ytop = yhi === ylo ? Math.max(1, yhi * 2) : yhi * 1.18;
  const sx = (v) => M.l + (xmax === xmin ? 0.5 : (v - xmin) / (xmax - xmin)) * pw;
  const sy = (v) => M.t + (1 - v / ytop) * ph;
  const line = sizes.map((s, i) => `${sx(s)},${sy(series[i])}`).join(' ');
  return (
    <div style={{ padding: 16 }}>
      {!chartOnly && <>
      <div style={{ fontSize: 14.5, fontWeight: 600, color, marginBottom: 5 }}>
        {good
          ? (isB ? 'Оптимально: берёт данные набором' : 'Оптимальный класс роста')
          : (isB ? 'Запрос в цикле — тормозит на объёме' : 'Неоптимально — число операций растёт слишком быстро')}
      </div>
      <p style={{ margin: '0 0 14px', fontSize: 12.5, color: 'var(--ink-300)', lineHeight: 1.5 }}>
        {good
          ? (isB
            ? `Сколько бы данных ни было, число ${unit} почти не меняется — решение обрабатывает всё разом. На большой базе останется быстрым.`
            : `Число ${unit} растёт не быстрее, чем нужно для этой задачи. На больших входах решение останется быстрым.`)
          : (isB
            ? `С ростом (${xlabel}) число ${unit} растёт почти пропорционально — на большой базе решение будет тормозить.`
            : `Число ${unit} растёт быстрее оптимума — на больших входах решение будет медленным.`)}
      </p>
      </>}
      <div>
        <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="xMidYMid meet" style={{ width: '100%', height: 'auto', display: 'block' }}>
          {/* Горизонтальные деления: без них пустота под линией читается как дыра, а не как
              шкала, и «во сколько раз выросло» приходится считать на глаз. */}
          {[0, 0.5, 1].map((k) => {
            const v = ytop * k, y = sy(v);
            return (
              <g key={k}>
                <line x1={M.l} y1={y} x2={M.l + pw} y2={y} stroke="var(--line-soft)" strokeWidth="1" strokeDasharray={k ? '3 4' : undefined} />
                <text x={M.l - 7} y={y + 3.5} textAnchor="end" fontFamily="var(--font-mono)" fontSize="9.5" fill="var(--ink-400)">{fmtCompact(v)}</text>
              </g>
            );
          })}
          <line x1={M.l} y1={M.t} x2={M.l} y2={M.t + ph} stroke="var(--line)" strokeWidth="1" />
          <line x1={M.l} y1={M.t + ph} x2={M.l + pw} y2={M.t + ph} stroke="var(--line)" strokeWidth="1" />
          <polyline points={line} fill="none" stroke={color} strokeWidth="2.5" strokeLinejoin="round" />
          {sizes.map((s, i) => (
            <g key={i}>
              <circle cx={sx(s)} cy={sy(series[i])} r="4.5" fill={color} stroke="var(--surface)" strokeWidth="1.5" />
              <text x={sx(s)} y={sy(series[i]) - 11} textAnchor="middle" fontFamily="var(--font-mono)" fontSize="11" fontWeight="700" fill="var(--ink-100)">{series[i]}</text>
              <text x={sx(s)} y={M.t + ph + 18} textAnchor="middle" fontFamily="var(--font-mono)" fontSize="10.5" fill="var(--ink-400)">{s}</text>
            </g>
          ))}
          <text x={M.l + pw / 2} y={H - 4} textAnchor="middle" fontFamily="var(--font-mono)" fontSize="10" fill="var(--ink-400)">{xlabel} →</text>
          <text x={0} y={M.t - 11} textAnchor="start" fontFamily="var(--font-mono)" fontSize="9.5" fill="var(--ink-400)">{unit}</text>
        </svg>
      </div>
      {!chartOnly && <>
      <div style={{ marginTop: 12, fontFamily: 'var(--font-mono)', fontSize: 11.5, color: 'var(--ink-400)' }}>
        класс роста: <span style={{ color, fontWeight: 700 }}>{growthF}</span>{pOptF != null ? <> · оптимум <span style={{ fontWeight: 700 }}>{pOptF}</span></> : ''} · чем ближе к горизонтали — тем лучше
      </div>
      <p style={{ margin: '10px 0 0', fontSize: 12, color: 'var(--ink-400)', lineHeight: 1.6 }}>
        <b style={{ color: 'var(--ink-300)' }}>Откуда числа.</b>{' '}
        {isB
          ? <><b style={{ color: 'var(--ink-300)' }}>По горизонтали</b> — размеры синтетической базы ({sizes.join(' → ')} записей), мы её постепенно наращиваем. <b style={{ color: 'var(--ink-300)' }}>Числа над точками</b> — сколько раз код сходил в СУБД на каждом размере. {sizeMult != null && grow != null ? <>База выросла в {sizeMult}× — {good ? <>обращения почти не изменились (<b style={{ color: 'var(--ink-300)' }}>{series[0]} → {series[series.length - 1]}</b>): данные берутся одним запросом.</> : <>обращения выросли примерно так же (<b style={{ color: 'var(--ink-300)' }}>{series[0]} → {series[series.length - 1]}</b>): запрос выполняется внутри цикла по записям.</>}</> : null}</>
          : <><b style={{ color: 'var(--ink-300)' }}>По горизонтали</b> — размеры входа, на которых прогнали код ({sizes.join(' → ')}, каждый вдвое больше предыдущего). <b style={{ color: 'var(--ink-300)' }}>Числа над точками</b> — сколько операций код выполнил на каждом входе (замер codestat OneScript). {sizeMult != null && grow != null ? <>Вход вырос в {sizeMult}×, операции — в {grow.toFixed(1).replace(/\.0$/, '')}×. Степень показывает, как быстро операции догоняют вход: <span style={{ fontFamily: 'var(--font-mono)' }}>N⁰</span> — не растут, <span style={{ fontFamily: 'var(--font-mono)' }}>N¹</span> — вровень (линейно), <span style={{ fontFamily: 'var(--font-mono)' }}>N²</span> — квадратично. Здесь <span style={{ color, fontWeight: 700, fontFamily: 'var(--font-mono)' }}>{growthF}</span>.</> : null}</>}
      </p>
      </>}
    </div>
  );
}

function ModelNavBtn({ model, rank, dir, navigate, fill }) {
  const [h, setH] = React.useState(false);
  const prev = dir === 'prev';
  const arrow = <span style={{ color: h ? 'var(--brand)' : 'var(--ink-400)', fontSize: 17, lineHeight: 1, flex: 'none', transition: 'color var(--dur-fast) var(--ease)' }}>{prev ? '‹' : '›'}</span>;
  const rankBadge = <span style={{ fontFamily: 'var(--font-mono)', fontSize: 10.5, color: 'var(--ink-400)', flex: 'none' }}>#{rank}</span>;
  const name = <span style={{ fontSize: 13, fontWeight: 600, color: 'var(--ink-100)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', minWidth: 0 }}>{model.name}</span>;
  return (
    <button onClick={() => navigate('model', model.id)} title={`${prev ? 'Выше' : 'Ниже'} по рангу: ${model.name} (#${rank})`}
      onMouseEnter={() => setH(true)} onMouseLeave={() => setH(false)}
      style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0, cursor: 'pointer',
        flex: fill ? '1 1 0' : '0 1 auto', maxWidth: fill ? 'none' : '46%',
        justifyContent: fill ? 'center' : (prev ? 'flex-start' : 'flex-end'),
        background: h ? 'var(--surface-raised)' : 'var(--surface)',
        border: `1px solid ${h ? 'var(--border-strong)' : 'var(--line)'}`,
        borderRadius: 'var(--radius-sm)', padding: '8px 13px',
        transition: 'background var(--dur-fast) var(--ease), border-color var(--dur-fast) var(--ease)' }}>
      {prev ? <>{arrow}{rankBadge}{name}</> : <>{name}{rankBadge}{arrow}</>}
    </button>
  );
}

// полоса пред/след по рангу — переиспользуется и вверху страницы, и внизу (чтобы на мобилке
// не листать наверх для смены модели). Кнопка та же — ModelNavBtn.
export function ModelNav({ prevModel, nextModel, idx, isMobile, navigate, style }) {
  if (!prevModel && !nextModel) return null;
  return (
    <div style={{ display: 'flex', gap: 8, justifyContent: 'space-between', ...style }}>
      {!isMobile && !prevModel && nextModel && <span style={{ flex: '0 0 auto' }} />}
      {prevModel && <ModelNavBtn model={prevModel} rank={prevModel.rank ?? idx} dir="prev" navigate={navigate} fill={isMobile} />}
      {nextModel && <ModelNavBtn model={nextModel} rank={nextModel.rank ?? idx + 2} dir="next" navigate={navigate} fill={isMobile} />}
    </div>
  );
}
