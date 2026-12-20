/* PRISM web — экран лидерборда. Все виды README, спроектированные по дизайн-системе.
   Вкладки: Сводка · Категория A · Категория B; в A/B — Баллы · Где ломается · Профиль.
   Виды собраны из примитивов DS (RankBadge, QScore, Badge, Tag) — не транскрипция таблиц. */
import React from 'react';
import { compareRank } from '../../lib/modelRank.js';
import { oLowCover } from '../../lib/coverage.js';
import { columns11, tips } from '../leaderboard/columns.jsx';
import { ModelPreview } from '../prism/ModelPreview.jsx';
import { BankSwitch } from '../prism/BankSwitch.jsx';
import { Hint, Tooltip } from '../chrome/Hint.jsx';
import { Icon } from '../chrome/Chrome.jsx';
import { EmptyNote, useLeaderFilters } from '../leaderboard/LeaderFilters.jsx';
import { Avatar } from '../core/Avatar.jsx';
import { Badge } from '../core/Badge.jsx';
import { Tag } from '../core/Tag.jsx';
import { RankBadge } from '../prism/RankBadge.jsx';
import { VendorLogo } from '../prism/VendorLogo.jsx';
import { EconomyView } from './Economy.jsx';
import { LeaderChart, TableExport, SummaryTableSvg, ScoresTableSvg } from '../prism/LeaderChart.jsx';
import { useIsMobile } from '../../lib/useMediaQuery.js';
import { DONATE_URL } from '../../lib/links.js';
import '../../styles/support.css';

import '../../styles/bank11.css';

const BASE = import.meta.env.BASE_URL;

// закреплённая слева колонка (имя модели остаётся видимым при горизонтальной прокрутке)
const stickyLeft = (bg) => ({ position: 'sticky', left: 0, zIndex: 1, background: bg });

// **жирный** внутри строки журнала → <b> (единственная разметка, которую поддерживаем).
// links — {имя модели: адрес карточки}: такое жирное имя становится ссылкой на карточку.
// Разметка записей журнала: **жирный** (имя модели превращается в ссылку на её карточку)
// и markdown-ссылка [текст](url) — ею записи ссылаются на отчёты и внешние материалы.
const inlineBold = (text, links) => String(text).split(/(\*\*[^*]+\*\*|\[[^\]]+\]\([^)]+\))/g).map((p, i) => {
  if (p.startsWith('**') && p.endsWith('**')) {
    const name = p.slice(2, -2);
    return links?.[name]
      ? <a key={i} className="changelog-model-link" href={links[name]}><b>{name}</b></a>
      : <b key={i}>{name}</b>;
  }
  const md = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(p);
  if (md) {
    const ext = /^https?:/.test(md[2]);
    return <a key={i} className="changelog-model-link" href={md[2]}
      target={ext ? '_blank' : undefined} rel={ext ? 'noopener noreferrer' : undefined}>{md[1]}</a>;
  }
  return p;
});
const modelLinks = (e) => Object.fromEntries((e.models || []).map((m) => [m.name, `${BASE}m/${m.id}/`]));

// две ленты в одной: курируемые записи журнала и релизы. Релиз, выпущенный в день записи,
// не дублирует её строкой, а прикрепляется к ней чипом версии — одна дата, одна карточка.
const mergeTimeline = (entries, releases) => {
  const out = [];
  const byDate = new Map();
  for (const e of entries || []) {
    const item = { ...e, kind: 'entry', releases: [] };
    out.push(item);
    if (!byDate.has(e.date)) byDate.set(e.date, item);
  }
  for (const r of releases || []) {
    const host = byDate.get(r.date);
    if (host) host.releases.push(r); else out.push(r);
  }
  return out.sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : 0));
};

// чип версии со ссылкой на релиз в GitHub
const ReleaseTag = ({ release }) => (
  <a className="changelog-release-tag" href={release.url} target="_blank" rel="noopener noreferrer"
     title={`релиз ${release.version} на GitHub`}>{release.version}</a>
);

// модалка журнала: весь список записей, закрывается по фону / Esc / крестику
function ChangelogModal({ entries, releases, onClose }) {
  React.useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose(); };
    document.addEventListener('keydown', onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => { document.removeEventListener('keydown', onKey); document.body.style.overflow = prev; };
  }, [onClose]);
  return (
    <div className="cl-modal-backdrop" onClick={onClose} role="dialog" aria-modal="true" aria-label="Журнал изменений">
      <div className="cl-modal" onClick={(e) => e.stopPropagation()}>
        <div className="cl-modal-head">
          <h2>Журнал изменений</h2>
          <button className="cl-modal-close" onClick={onClose} aria-label="Закрыть">✕</button>
        </div>
        <div className="cl-modal-body">
          <p className="cl-modal-intro">
            Здесь собраны <b>основные события PRISM</b>: новые модели, задачи,
            пересчёты оценок и итоги выпусков.
          </p>
          <div className="changelog-list">
            {mergeTimeline(entries, releases).map((e, i) => e.kind === 'release' ? (
              <article key={e.version} className="changelog-entry is-release">
                <div className="changelog-date">
                  <span>{e.dateFull}</span>
                  <ReleaseTag release={e} />
                </div>
                <a className="changelog-release-title" href={e.url} target="_blank" rel="noopener noreferrer">
                  {e.title || 'релиз на GitHub'} <span aria-hidden="true">→</span>
                </a>
              </article>
            ) : (
              <article key={e.date} className={i === 0 ? 'changelog-entry is-latest' : 'changelog-entry'}>
                <div className="changelog-date">
                  <span>{e.dateFull}</span>
                  {(e.releases.length > 0 || e.version) && (
                    <span className="changelog-versions">
                      {e.releases.map((r) => <ReleaseTag key={r.version} release={r} />)}
                      {/* Версия объявлена в записи, а тега ещё нет: показываем чип без ссылки,
                          иначе она вела бы на несуществующую страницу релиза. */}
                      {e.version && !e.releases.some((r) => r.version === e.version) && (
                        <span className="changelog-release-tag" title={`версия ${e.version}`}>{e.version}</span>
                      )}
                    </span>
                  )}
                </div>
                <h3 className="changelog-title">{inlineBold(e.title)}</h3>
                {e.summary && <p className="changelog-summary">{inlineBold(e.summary, modelLinks(e))}</p>}
                {e.items?.length > 0 && <ul className="changelog-items">{e.items.map((it, j) => <li key={j}>{inlineBold(it, modelLinks(e))}</li>)}</ul>}
                {/* Абзацы после списка: итоги записи. Раньше парсер приклеивал их к
                    последнему пункту, и вывод читался как один разбухший пункт. */}
                {e.outro?.map((t, j) => <p key={j} className="changelog-summary">{inlineBold(t, modelLinks(e))}</p>)}
              </article>
            ))}
          </div>
        </div>
        <div className="cl-modal-foot">
          <a href="https://github.com/genlab-1c/prism/blob/main/CHANGELOG.md" target="_blank" rel="noopener noreferrer">полный список изменений на GitHub →</a>
          <a className="cl-modal-rss" href={`${BASE}feed.xml`} target="_blank" rel="noopener noreferrer">
            <Icon name="rss" size={13} stroke={2} /> подписаться через RSS
          </a>
        </div>
      </div>
    </div>
  );
}

// лента «что нового»: тонкая строка с верхней записью; по клику — модалка со всем журналом
function WhatsNew({ entries, releases }) {
  const [open, setOpen] = React.useState(false);
  const entry = entries?.[0];
  if (!entry) return null;
  return (
    <>
      <div className="whatsnew-row">
      <button className="whatsnew" onClick={() => setOpen(true)} aria-label="Что нового — открыть журнал изменений">
        <span className="whatsnew-eyebrow"><span className="whatsnew-dot" />что нового</span>
        <span className="whatsnew-date">{entry.dateShort}</span>
        <span className="whatsnew-title">{inlineBold(entry.title)}</span>
        <span className="whatsnew-more">все изменения <span className="whatsnew-arrow">→</span></span>
      </button>
      <a className="whatsnew-rss" href={`${BASE}feed.xml`} target="_blank" rel="noopener noreferrer"
         title="RSS-лента изменений" aria-label="RSS-лента изменений">
        <Icon name="rss" size={14} stroke={2} />
      </a>
      </div>
      {open && <ChangelogModal entries={entries} releases={releases} onClose={() => setOpen(false)} />}
    </>
  );
}

const AXIS_COLOR = { S: 'var(--axis-s)', M: 'var(--axis-m)', O: 'var(--axis-o)', P: 'var(--axis-p)' };
// исходы воронки: цвет на каждый, от лучшего к худшему
const BUCKETS = [
  ['решено', 'var(--axis-o)'],
  ['неверный ответ', '#d8b13e'],
  ['ошибка выполнения', '#dd7a3b'],
  ['не компилируется', 'var(--danger)'],
];

/* ===================== общие примитивы ===================== */
function Shield({ label, value, tone = 'neutral', icon }) {
  const tones = { neutral: 'var(--ink-200)', ok: 'var(--ok)', brand: 'var(--brand)', s: 'var(--axis-s)' };
  return (
    <span style={{ display: 'inline-flex', alignItems: 'stretch', borderRadius: 'var(--radius-xs)', overflow: 'hidden', border: '1px solid var(--line)', fontFamily: 'var(--font-mono)', fontSize: 11, lineHeight: 1, height: 20 }}>
      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5, padding: '0 7px', background: 'var(--surface-sunken)', color: 'var(--ink-400)' }}>{icon && <Icon name={icon} size={11} />}{label}</span>
      <span style={{ display: 'inline-flex', alignItems: 'center', padding: '0 7px', background: 'var(--surface-raised)', color: tones[tone] || tones.neutral, fontWeight: 600 }}>{value}</span>
    </span>
  );
}

const tokenFormat = new Intl.NumberFormat('ru-RU', { notation: 'compact', maximumFractionDigits: 1 });
function TokenBadge({ usage, total = false }) {
  const { tokens, measured, attempts, historical } = usage;
  const rounded = tokens >= 1000 && tokens < 1e6 ? Math.round(tokens / 1000) * 1000 : tokens;
  const prefix = measured < attempts ? '≥' : historical || tokens >= 1000 ? '≈' : '';
  const count = historical || measured ? prefix + tokenFormat.format(rounded) : '—';
  return <Shield label={total ? 'токенов всего' : 'токенов'} value={count} />;
}

// быстрый старт: git clone + раскрывающийся список команд (как в README)
const QUICK_CMDS = [
  ['cd prism && uv sync --locked', 'Установить зависимости из uv.lock'],
  ['uv run prism doctor', 'Проверить окружение и доступ к API'],
  ['uv run prism tasks', 'Посмотреть открытые задачи текущего выпуска'],
  ['uv run prism run --tasks P1-1-001 --mock --score later --yes', 'Записать пробный ответ без API, Docker и 1С'],
  ['uv run prism experiments', 'Найти ID и статус эксперимента'],
  ['uv run prism run --tasks P1-1-001 --models deepseek-v4-flash@openrouter --dry-run', 'Проверить план и оценить стоимость без вызова модели'],
  ['uv run prism leaderboard --release prism-1.0-0626', 'Открыть итоговый рейтинг PRISM-1.0'],
];
function CmdLine({ cmd, hint, primary }) {
  const [copied, setCopied] = React.useState(false);
  return (
    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, padding: primary ? '11px 14px' : '8px 14px', borderTop: primary ? 'none' : '1px solid var(--line)' }}>
      <div style={{ minWidth: 0 }}>
        <code style={{ fontFamily: 'var(--font-mono)', fontSize: primary ? 13 : 12.5, color: 'var(--ink-100)', whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', display: 'block' }}>
          <span style={{ color: 'var(--axis-o)', userSelect: 'none' }}>$ </span>{cmd}
        </code>
        {hint && <span style={{ fontFamily: 'var(--font-mono)', fontSize: 10.5, color: 'var(--ink-400)' }}>{hint}</span>}
      </div>
      <button aria-label={`Скопировать команду ${cmd}`} onClick={async () => {
        try { await navigator.clipboard.writeText(cmd); setCopied(true); }
        catch { setCopied('error'); }
        setTimeout(() => setCopied(false), 1500);
      }}
        style={{ display: 'inline-flex', alignItems: 'center', gap: 6, background: 'none', border: 'none', cursor: 'pointer', color: copied ? 'var(--ok)' : 'var(--ink-400)', fontFamily: 'var(--font-mono)', fontSize: 11.5, flex: 'none' }}>
        <Icon name={copied === true ? 'check' : 'copy'} size={14} />{copied === 'error' ? 'Ошибка' : copied ? 'Готово' : 'Копировать'}
      </button>
    </div>
  );
}
function QuickStart({ repo }) {
  const [open, setOpen] = React.useState(false);
  const clone = `git clone ${repo?.url || 'https://github.com/genlab-1c/prism'}`;
  return (
    <div style={{ background: 'var(--surface-sunken)', border: '1px solid var(--line)', borderRadius: 'var(--radius-md)', overflow: 'hidden' }}>
      <CmdLine cmd={clone} primary />
      {open && QUICK_CMDS.map(([cmd, hint]) => <CmdLine key={cmd} cmd={cmd} hint={hint} />)}
      <button onClick={() => setOpen((v) => !v)}
        style={{ width: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6, background: 'var(--surface)', border: 'none', borderTop: '1px solid var(--line)', cursor: 'pointer', color: 'var(--ink-400)', fontFamily: 'var(--font-mono)', fontSize: 11.5, padding: '7px' }}>
        <Icon name={open ? 'arrowUp' : 'arrowDown'} size={13} />{open ? 'свернуть' : 'команды бенчмарка'}
      </button>
    </div>
  );
}

export function Tab({ label, short, sub, active, onClick, compact }) {
  return (
    <button aria-pressed={active} onClick={onClick} style={{ background: 'none', border: 'none', borderBottom: `2px solid ${active ? 'var(--brand)' : 'transparent'}`, cursor: 'pointer',
      padding: compact ? '0 2px 10px' : '0 2px 12px', display: 'flex', flexDirection: 'column', gap: 2, marginBottom: -1,
      flex: compact ? 1 : 'none', alignItems: compact ? 'center' : 'flex-start', textAlign: compact ? 'center' : 'left' }}>
      <span style={{ fontFamily: 'var(--font-mono)', fontSize: compact ? 12.5 : 13.5, fontWeight: 600, whiteSpace: 'nowrap', color: active ? 'var(--ink-100)' : 'var(--ink-400)' }}>{compact ? (short || label) : label}</span>
      {sub && !compact && <span style={{ fontSize: 11.5, color: 'var(--ink-400)' }}>{sub}</span>}
    </button>
  );
}

export function LeaderTabs({ children }) {
  const isMobile = useIsMobile();
  return <div className="leader-tabs" style={{ display: 'flex', gap: isMobile ? 8 : 28,
    borderBottom: '1px solid var(--line)', marginBottom: isMobile ? 18 : 24 }}>
    {children}
  </div>;
}

export function Segmented({ items, value, onChange }) {
  return (
    <div style={{ display: 'inline-flex', gap: 2, padding: 3, background: 'var(--surface-sunken)', border: '1px solid var(--line)', borderRadius: 'var(--radius-md)' }}>
      {items.map((it) => {
        const on = it.key === value;
        return <button key={it.key} onClick={() => onChange(it.key)} style={{ border: 'none', cursor: 'pointer', borderRadius: 'var(--radius-sm)', padding: '7px 15px', fontFamily: 'var(--font-mono)', fontSize: 12.5, fontWeight: on ? 600 : 500, background: on ? 'var(--surface-raised)' : 'transparent', color: on ? 'var(--ink-100)' : 'var(--ink-400)', transition: 'background var(--dur-fast) var(--ease)' }}>{it.label}</button>;
      })}
    </div>
  );
}

export function Identity({ m, size = 38, gap = 13, wrap = false, nameSize = 15, openHint = false }) {
  // wrap — имя переносится в 2 строки вместо обрезки многоточием (мобила: узкая колонка, длинные имена)
  const nameStyle = wrap
    ? { display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical', overflow: 'hidden', lineHeight: 1.2 }
    : { whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' };
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap, minWidth: 0 }}>
      <VendorLogo vendor={m.vendor} name={m.name} size={size} />
      <div style={{ minWidth: 0 }}>
        {openHint ? (
          // имя ведёт себя как ссылка: при наведении на строку подсвечивается, рядом стрелка
          <div style={{ display: 'flex', alignItems: 'baseline', gap: 6, minWidth: 0 }}>
            <div className="lb-name" style={{ fontFamily: 'var(--font-sans)', fontSize: nameSize, fontWeight: 600, minWidth: 0, ...nameStyle }}>{m.name}</div>
            <span className="lb-arrow" aria-hidden="true">→</span>
          </div>
        ) : (
          <div style={{ fontFamily: 'var(--font-sans)', fontSize: nameSize, fontWeight: 600, color: 'var(--ink-100)', ...nameStyle }}>{m.name}{m.effort && <span className="lb-effort"> ({m.effort})</span>}</div>
        )}
        <div style={{ fontFamily: 'var(--font-mono)', fontSize: 11.5, color: m.preview ? 'var(--ink-300)' : 'var(--ink-400)', marginTop: 1 }}>{m.family}{m.provider && ' · ' + m.provider}{m.preview && m.inference !== m.provider && ' → ' + m.inference}{m.reasoning?.label && <span title={m.reasoning.description}> · {m.reasoning.label}</span>}</div>
      </div>
    </div>
  );
}

const card = { background: 'var(--surface)', border: '1px solid var(--line)', borderRadius: 'var(--radius-lg)' };
// скруглённая шапка таблицы (без sticky — иначе ломается внутри горизонтального скролла)
const headStick = { borderRadius: 'var(--radius-lg) var(--radius-lg) 0 0' };
// обёртка плотной таблицы: на узких экранах едет горизонтально, не ломая страницу
export function TableScroll({ minWidth = 640, children }) {
  return (
    <div style={{ ...card, overflowX: 'auto' }}>
      <div style={{ minWidth }}>{children}</div>
    </div>
  );
}
function SupportCard() {
  return (
    <aside className="support-card" aria-labelledby="support-title">
      <h2 id="support-title">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
        <path d="M12 20.5 4.2 12.9a4.7 4.7 0 0 1 0-6.7 4.7 4.7 0 0 1 6.7 0l1.1 1.1 1.1-1.1a4.7 4.7 0 0 1 6.7 0 4.7 4.7 0 0 1 0 6.7L12 20.5Z"
          stroke="var(--brand)" strokeWidth="1.8" strokeLinejoin="round" />
      </svg>
        Поддержать PRISM
      </h2>
      <p>PRISM развивается силами автора и сообщества. Ваша поддержка поможет протестировать больше языковых моделей в новом выпуске PRISM‑1.1.</p>
      <a href={DONATE_URL} target="_blank" rel="noopener noreferrer">
        Поддержать проект <span aria-hidden="true">↗</span>
      </a>
    </aside>
  );
}

export function ListRow({ grid, i, top, onClick, tip, label, gap = 18, pad = '14px 20px', children }) {
  const [h, setH] = React.useState(false);
  const [pos, setPos] = React.useState(null);
  return (
    <div role={onClick ? "button" : undefined} tabIndex={onClick ? 0 : undefined} onClick={onClick} className="lb-row" aria-label={label}
      onMouseEnter={() => setH(true)}
      onMouseLeave={() => { setH(false); setPos(null); }}
      onMouseMove={tip ? (e) => setPos({ x: e.clientX, y: e.clientY }) : undefined}
      style={{ display: 'grid', gridTemplateColumns: grid, gap, alignItems: 'center', padding: pad, cursor: onClick ? 'pointer' : 'default',
        borderTop: i ? '1px solid var(--line)' : 'none',
        background: h ? 'var(--surface-raised)' : (top ? 'var(--top-tint)' : 'transparent'),
        boxShadow: top && !h ? 'inset 2px 0 0 var(--brand)' : 'none',
        transition: 'background var(--dur) var(--ease)' }}>
      {children}
      {tip && h && pos && <Tooltip x={pos.x} y={pos.y} text={tip} />}
    </div>
  );
}
export const colHead = (extra = {}) => ({ fontFamily: 'var(--font-mono)', fontSize: 11, fontWeight: 700, letterSpacing: '0.06em', textTransform: 'uppercase', color: 'var(--ink-400)', ...extra });

/* ===================== вид: Баллы (overall, плотная сортируемая таблица) ===================== */
function SortHead({ label, axis, sortKey, dir, onSort }) {
  const active = sortKey === axis;
  return (
    <button onClick={() => onSort(axis)} style={{ background: 'none', border: 'none', cursor: 'pointer', padding: 0, display: 'inline-flex', alignItems: 'center', gap: 4, justifyContent: 'flex-end', width: '100%', ...colHead(), color: active ? (AXIS_COLOR[axis] || 'var(--brand)') : 'var(--ink-400)' }}>
      {label}<Icon name={active ? (dir === 'desc' ? 'arrowDown' : 'arrowUp') : 'arrowUpDown'} size={12} style={{ opacity: active ? 1 : 0.5 }} />
    </button>
  );
}
// Мало ли покрытие у оси O: она считается только на дошедших до замера задачах, и среднее
// по паре задач рядом со средним по восемнадцати выглядит сравнимым, не будучи им.
// Порог — половина задач категории; ниже — значение приглушаем и подписываем покрытием.
// Полнота рядом с общим баллом: Q усредняет ТОЛЬКО измеренные оси, поэтому одинаковое
// число при 100% и при 50% — разные утверждения (конституция, quality_score.coverage_required).
// Показываем, лишь когда что-то не измерено: у полных записей подпись была бы шумом.
export function QCell({ q, done, total }) {
  const partial = done != null && total ? done < total : false;
  const num = <span style={{ fontFamily: 'var(--font-mono)', fontVariantNumeric: 'tabular-nums', fontSize: 19, fontWeight: 700, color: qColorSum(q) }}>{q.toFixed(2)}</span>;
  if (!partial) return <span style={{ textAlign: 'right', display: 'flex', flexDirection: 'column', alignItems: 'flex-end', lineHeight: 1.1 }}>{num}</span>;
  return (
    <Hint text={`Q посчитан по ${done} осям из ${total}: остальные проверки не состоялись и в среднее не вошли`}
      style={{ textAlign: 'right', display: 'flex', flexDirection: 'column', alignItems: 'flex-end', lineHeight: 1.1 }}>
      {num}
      <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--ink-400)', whiteSpace: 'nowrap' }}>{done}/{total} осей</span>
    </Hint>
  );
}



export function ScoreCell({ v, axis, cover, measured, attempts, precision }) {
  const has = v != null;
  const partial = has && measured < attempts;
  const low = axis === 'O' && has && oLowCover(cover);
  return (
    <div title={low ? `O измерена только на ${cover.oN} задачах из ${cover.n} — остальной код не дошёл до замера` : undefined}
      style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: attempts ? 3 : 5 }}>
      <span style={{ fontFamily: 'var(--font-mono)', fontVariantNumeric: 'tabular-nums', opacity: partial ? 0.6 : 1, fontSize: 14, fontWeight: 600, color: has && !low ? 'var(--ink-100)' : 'var(--ink-400)' }}>{has ? v.toFixed(precision ?? (attempts ? 2 : 1)) : '—'}</span>
      {low
        ? <span style={{ fontFamily: 'var(--font-mono)', fontSize: 9.5, lineHeight: '3px', color: 'var(--ink-400)' }}>{cover.oN}/{cover.n}</span>
        : <div style={{ width: 40, height: 2, flex: 'none', borderRadius: 2, background: 'var(--track-bg)', overflow: 'hidden' }}>{has && <div style={{ width: `${(v / 10) * 100}%`, height: '100%', background: AXIS_COLOR[axis] }} />}</div>}
      {attempts != null && <small className="bank11-coverage">{partial ? `${measured}/${attempts}` : '\u00a0'}</small>}
    </div>
  );
}
export function OverallTable({ cat, models, navigate, rankSource, spreadLabel = false, showSolved = false }) {
  const isMobile = useIsMobile();
  const axes = cat === 'A' ? ['S', 'M', 'O'] : ['S', 'M', 'O', 'P'];
  const grid = cat === 'A' ? '34px minmax(170px,1fr) 52px 52px 52px 64px 50px 78px' : showSolved
    ? '34px minmax(240px,1fr) repeat(4,64px) 8px 90px 82px 50px 76px'
    : '34px minmax(160px,1fr) 48px 48px 48px 48px 60px 50px 76px';
  const [sortKey, setSortKey] = React.useState('q');
  const [dir, setDir] = React.useState('desc');
  const onSort = (k) => { if (k === sortKey) setDir((d) => (d === 'desc' ? 'asc' : 'desc')); else { setSortKey(k); setDir('desc'); } };
  const qKey = cat === 'A' ? 'qA' : 'qB';
  // ранг по Q — из полного зачёта (rankSource), даже когда строки отфильтрованы
  const qRank = {};
  [...(rankSource || models)].filter((m) => m[qKey] != null).sort((a, b) => compareRank(a, b, cat)).forEach((m, i) => { qRank[m.id] = i + 1; });
  const rows = models.filter((m) => m[qKey] != null && m[cat]).sort((a, b) => {
    if (sortKey === 'q') return compareRank(a, b, cat) * (dir === 'desc' ? 1 : -1);
    const av = a[cat][sortKey] ?? -1;
    const bv = b[cat][sortKey] ?? -1;
    return dir === 'desc' ? bv - av : av - bv;
  });
  if (!rows.length) return <EmptyNote />;

  if (isMobile) {
    // мобила: без горизонтального скролла (как сводка) — ранг + модель + оси строкой + Q + шеврон
    return (
      <div>
        {rows.map((m, i) => {
          const r = qRank[m.id];
          return (
            <ListRow key={m.id} grid="26px 1fr auto" gap={9} pad="11px 12px" i={i} top={r === 1} onClick={() => navigate('model', m.id)}>
              <RankBadge rank={r} size={26} />
              <div style={{ minWidth: 0 }}>
                <Identity m={m} size={30} gap={9} wrap nameSize={14} />
                <div style={{ display: 'flex', gap: 10, marginTop: 6, flexWrap: 'wrap' }}>
                  {axes.map((a) => {
                    const low = a === 'O' && m[cat][a] != null && oLowCover({ oN: m[cat].oN, n: m[cat].attempts });
                    return (
                      <span key={a} style={{ fontFamily: 'var(--font-mono)', fontSize: 11.5, color: 'var(--ink-400)', fontVariantNumeric: 'tabular-nums' }}>
                        <span style={{ color: AXIS_COLOR[a], fontWeight: 700 }}>{a}</span>{' '}
                        <span style={{ color: low ? 'var(--ink-400)' : 'var(--ink-100)', fontWeight: 600 }}>{m[cat][a] != null ? m[cat][a].toFixed(1) : '—'}</span>
                        {low && <span style={{ fontSize: 9.5 }}> {m[cat].oN}/{m[cat].attempts}</span>}
                      </span>
                    );
                  })}
                  {showSolved && <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11.5, fontWeight: 700, color: solvedColor(m[cat].solved) }}>Решено {m[cat].solved == null ? '—' : `${Math.round(m[cat].solved * 100)}%`}</span>}
                  {m[cat].margin != null && <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11.5, color: 'var(--ink-400)' }}>{spreadLabel ? 'Δ' : '±'}{m[cat].margin.toFixed(1)}</span>}
                </div>
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end' }}>
                  <span style={{ fontFamily: 'var(--font-mono)', fontSize: 9.5, letterSpacing: '0.04em', color: 'var(--ink-400)' }}>Q</span>
                  <span style={{ fontFamily: 'var(--font-mono)', fontVariantNumeric: 'tabular-nums', fontSize: 15, fontWeight: 700, lineHeight: 1.1, color: 'var(--ink-100)' }}>{m[qKey].toFixed(2)}</span>
                  {m[cat].axesDone != null && m[cat].axesTotal && m[cat].axesDone < m[cat].axesTotal && (
                    <span style={{ fontFamily: 'var(--font-mono)', fontSize: 8.5, lineHeight: 1.2, color: 'var(--ink-400)', whiteSpace: 'nowrap' }}>{m[cat].axesDone}/{m[cat].axesTotal} осей</span>
                  )}
                </div>
                <span style={{ color: 'var(--ink-400)', fontSize: 19, lineHeight: 1 }}>›</span>
              </div>
            </ListRow>
          );
        })}
      </div>
    );
  }

  return (
    <TableScroll minWidth={cat === 'A' ? 680 : showSolved ? 996 : 720}>
      <div style={{ display: 'grid', gridTemplateColumns: grid, gap: showSolved ? 12 : 14, alignItems: 'center', padding: '0 20px', height: 40, background: 'var(--surface-sunken)', borderBottom: '1px solid var(--line)', ...headStick }}>
        <span style={colHead()}>#</span><span style={colHead()}>модель</span>
        {axes.map((a) => <SortHead key={a} label={a} axis={a} sortKey={sortKey} dir={dir} onSort={onSort} />)}
        {showSolved && <span aria-hidden="true" />}
        <SortHead label="Q" axis="q" sortKey={sortKey} dir={dir} onSort={onSort} />
        {showSolved && <SortHead label="решено" axis="solved" sortKey={sortKey} dir={dir} onSort={onSort} />}
        <span style={colHead({ textAlign: 'right' })} title={spreadLabel ? 'Средняя абсолютная разница балла Q между попытками одной задачи' : undefined}>{spreadLabel ? 'ΔQ' : '±'}</span><span style={colHead({ textAlign: 'right' })}>цена</span>
      </div>
      {rows.map((m) => {
        const r = qRank[m.id];
        return (
          <div key={m.id} role="button" tabIndex={0} className="lb-row" aria-label={`Открыть результаты ${m.name}`}
            onClick={() => navigate('model', m.id)} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); navigate('model', m.id); } }}
            style={{ display: 'grid', gridTemplateColumns: grid, gap: showSolved ? 12 : 14, alignItems: 'center', padding: '0 20px', height: 56, borderTop: '1px solid var(--line)', cursor: 'pointer', background: r === 1 ? 'var(--top-tint)' : 'transparent', boxShadow: r === 1 ? 'inset 2px 0 0 var(--brand)' : 'none' }}
            onMouseEnter={(e) => (e.currentTarget.style.background = 'var(--surface-raised)')}
            onMouseLeave={(e) => (e.currentTarget.style.background = r === 1 ? 'var(--top-tint)' : 'transparent')}>
            <RankBadge rank={r} size={32} />
            <Identity m={m} size={32} openHint />
            {axes.map((a) => <ScoreCell key={a} v={m[cat][a]} axis={a} cover={a === 'O' ? { oN: m[cat].oN, n: m[cat].attempts } : null} />)}
            {showSolved && <span aria-hidden="true" />}
            <QCell q={m[qKey]} done={m[cat].axesDone} total={m[cat].axesTotal} />
            {showSolved && <span style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', textDecoration: 'none', fontFamily: 'var(--font-mono)', fontVariantNumeric: 'tabular-nums', fontSize: 14, fontWeight: 700, color: solvedColor(m[cat].solved) }}>{m[cat].solved == null ? '—' : <>{Math.round(m[cat].solved * 100)}%<span style={{ fontSize: 10, fontWeight: 400, color: 'var(--ink-400)' }}>решено</span></>}</span>}
            <span style={{ textAlign: 'right', fontFamily: 'var(--font-mono)', fontSize: 11.5, color: 'var(--ink-400)' }}>{m[cat].margin != null ? `${spreadLabel ? '' : '±'}${m[cat].margin.toFixed(spreadLabel ? 2 : 1)}` : '—'}</span>
            <span style={{ textAlign: 'right', fontFamily: 'var(--font-mono)', fontSize: 11.5, color: 'var(--ink-400)' }}>{m.cost}</span>
          </div>
        );
      })}
    </TableScroll>
  );
}

/* ===================== вид: Сводка ===================== */
// доля решённых: цвет по уровню — мгновенно виден разрыв A/B
const solvedColor = (s) => (s == null ? 'var(--ink-400)' : s >= 0.8 ? 'var(--axis-o)' : s >= 0.4 ? 'var(--ink-100)' : 'var(--ink-300)');

export function SolvedStat({ solved, compact = false }) {
  if (solved == null) return <span style={{ fontFamily: 'var(--font-mono)', fontSize: 12, color: 'var(--ink-400)' }}>не измерялось</span>;
  const pct = compact ? Math.round(solved * 1000) / 10 : Math.round(solved * 100);
  return (
    <div style={{ display: 'flex', alignItems: 'baseline', gap: 3 }}>
      <span style={{ fontFamily: 'var(--font-mono)', fontVariantNumeric: 'tabular-nums', fontSize: compact ? 17 : 25, fontWeight: 700, letterSpacing: '-0.01em', lineHeight: 1, color: solvedColor(solved) }}>{pct}</span>
      <span style={{ fontFamily: 'var(--font-mono)', fontSize: 13, fontWeight: 600, color: solvedColor(solved), opacity: 0.7 }}>%</span>
      <span style={{ marginLeft: compact ? 2 : 8, fontFamily: 'var(--font-mono)', fontSize: 10.5, letterSpacing: '0.04em', color: 'var(--ink-400)' }}>решено</span>
    </div>
  );
}
// компактный процент «решено» для мобильной строки: лейбл A/B сверху, число снизу
function MobPct({ label, solved }) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 1, minWidth: 32 }}>
      <span style={{ fontFamily: 'var(--font-mono)', fontSize: 9.5, letterSpacing: '0.04em', color: 'var(--ink-400)' }}>{label}</span>
      {solved == null
        ? <span style={{ fontFamily: 'var(--font-mono)', fontSize: 13, color: 'var(--ink-400)' }}>—</span>
        : <span style={{ fontFamily: 'var(--font-mono)', fontVariantNumeric: 'tabular-nums', fontSize: 15, fontWeight: 700, lineHeight: 1, color: solvedColor(solved) }}>{Math.round(solved * 100)}<span style={{ fontSize: 10, opacity: 0.7 }}>%</span></span>}
    </div>
  );
}
// крупный балл Q — главная (сортирующая) цифра сводки; цвет по уровню, как у «решено»
const qColorSum = (q) => (q == null ? 'var(--ink-400)' : q >= 8 ? 'var(--axis-o)' : q >= 6 ? 'var(--brand)' : q >= 4 ? 'var(--ink-100)' : 'var(--ink-300)');
function QStat({ q, done, total }) {
  // Охват идёт рядом с Q везде, где Q публикуется (metrics/smop.yaml, coverage_required):
  // балл усредняет ТОЛЬКО измеренные оси, поэтому без охвата два числа несопоставимы.
  // В штуках, а не в долях: «71 из 125» сразу видно, «57%» надо ещё переводить в смысл.
  const partial = done != null && total ? done < total : false;
  const num = (
    <div style={{ display: 'flex', alignItems: 'baseline', gap: 4 }}>
      <span style={{ fontFamily: 'var(--font-mono)', fontVariantNumeric: 'tabular-nums', fontSize: 22, fontWeight: 700, letterSpacing: '-0.01em', lineHeight: 1, color: qColorSum(q) }}>{q != null ? q.toFixed(2) : '—'}</span>
      <span style={{ fontFamily: 'var(--font-mono)', fontSize: 10.5, color: 'var(--ink-400)' }}>/ 10</span>
    </div>
  );
  if (!partial) return <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 2 }}>{num}</div>;
  return (
    <Hint text={`Q посчитан по ${done} осям из ${total}: остальные проверки не состоялись и в среднее не вошли`}
      style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 2 }}>
      {num}
      <span style={{ fontFamily: 'var(--font-mono)', fontSize: 9.5, color: 'var(--ink-400)', whiteSpace: 'nowrap' }}>{done}/{total} осей</span>
    </Hint>
  );
}
// компактный Q для мобильной строки: лейбл сверху, балл снизу
// На узком экране подписи не развернуть, поэтому охват идёт третьей строкой под баллом:
// тултипа на касании нет, а Q без охвата публиковать нельзя (metrics/smop.yaml).
function MobQ({ q, done, total }) {
  const partial = done != null && total ? done < total : false;
  return (
    <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 1, minWidth: 46 }}>
      <span style={{ fontFamily: 'var(--font-mono)', fontSize: 9.5, letterSpacing: '0.04em', color: 'var(--ink-400)' }}>Q</span>
      <span style={{ fontFamily: 'var(--font-mono)', fontVariantNumeric: 'tabular-nums', fontSize: 16, fontWeight: 700, lineHeight: 1, color: qColorSum(q) }}>{q != null ? q.toFixed(2) : '—'}</span>
      {partial && <span style={{ fontFamily: 'var(--font-mono)', fontSize: 8.5, lineHeight: 1.2, color: 'var(--ink-400)', whiteSpace: 'nowrap' }}>{done}/{total} осей</span>}
    </div>
  );
}
export function SummaryView({ models, navigate, ranks, columns, meta }) {
  const [scope, setScope] = React.useState('all');
  const [sortKey, setSortKey] = React.useState('qOverall');
  const [dir, setDir] = React.useState('desc');
  const onSort = key => {
    setDir(key === sortKey ? (dir === 'desc' ? 'asc' : 'desc') : key === 'spread' ? 'asc' : 'desc');
    setSortKey(key);
  };
  const isMobile = useIsMobile();
  // Срез по Q выбираем до сортировки по остальным колонкам.
  const ranked = [...models].sort((a, b) => ranks[a.id] - ranks[b.id]);
  const rows = (scope === 'all' ? ranked : ranked.slice(0, 10)).sort((a, b) => {
    if (sortKey === 'qOverall') return compareRank(a, b) * (dir === 'desc' ? 1 : -1);
    if (a[sortKey] == null || b[sortKey] == null) return Number(a[sortKey] == null) - Number(b[sortKey] == null);
    return (a[sortKey] - b[sortKey]) * (dir === 'desc' ? -1 : 1);
  });
  const name = columns ? 'prism_1.1_summary' : 'prism_summary';
  return <>
    <p style={{ margin: isMobile ? '0 0 10px' : '0 0 14px', fontSize: isMobile ? 12 : 13, color: columns ? 'var(--ink-300)' : 'var(--ink-400)', lineHeight: 1.5 }}>
      {columns ? <>В балле <b>Q</b> все задачи имеют одинаковый вес. «Решено» — пройдены функциональные тесты. «Принято» — выполнены также требования к платформе и оптимальности. {isMobile ? 'Нажмите на модель, чтобы увидеть параметры прогона.' : ''}</> :
        <>Модели отсортированы по среднему баллу <b style={{ color: 'var(--ink-200)' }}>Q</b> — итоговой оценке метрики SMOP по четырём осям. «Решено» рядом — доля задач, где код прошёл все скрытые тесты (для контекста).{isMobile ? ' Нажмите на модель — откроется её код по задачам.' : ''}</>}
    </p>
    <TableExport scope={scope} setScope={setScope} count={models.length} name={`${name}_${scope}`}
      disabledReason={columns && meta.version === '1.1' ? 'Скачивание таблицы PRISM-1.1 в SVG и PNG временно недоступно.' : undefined}
      render={(ref, C) => <SummaryTableSvg svgRef={ref} rows={rows} meta={meta} C={C} columns={columns} ranks={ranks} />} />
    <SummaryRows {...{ rows, ranks, navigate, columns, sortKey, dir, onSort, isMobile }} />
  </>;
}

function SummaryRows({ rows, ranks, navigate, columns, sortKey, dir, onSort, isMobile }) {
  const identity = (m, props) => columns
    ? <ModelPreview model={m}><Identity m={m} {...props} /></ModelPreview>
    : <Identity m={m} openHint={!!navigate && !isMobile} {...props} />;
  const rankOf = (m, i) => ranks?.[m.id] ?? i + 1;
  const sortHead = (key, label) => <Hint key={key} text={tips[key]}><SortHead axis={key} label={label} {...{ sortKey, dir, onSort }} /></Hint>;
  const metrics = m => columns.map(c => <div key={c.key} className="summary-metric" data-metric={c.key}>
    {isMobile && <Hint text={tips[c.key]} focusable style={colHead()}>{c.label}</Hint>}
    {c.render(m)}
  </div>);

  if (!rows.length) return <EmptyNote />;

  if (isMobile) {
    // мобила: строка без горизонтального скролла — ранг + модель + Q + компактные A/B + шеврон (тап → код)
    return (
      <div>
        {rows.map((m, i) => (
          <ListRow key={m.id} grid="26px 1fr auto" gap={8} pad="11px 12px" i={i} top={rankOf(m, i) === 1} onClick={navigate && (() => navigate('model', m.id))}>
            <RankBadge rank={rankOf(m, i)} size={26} />
            {identity(m, { size:30, gap:9, wrap:true, nameSize:14 })}
            {columns ? <>
              <Hint text={tips.qOverall} focusable><QCell q={m.qOverall} /></Hint>
              <div className="summary-mobile-metrics">{metrics(m)}</div>
            </> : <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
              <MobPct label="A" solved={m.A?.solved} />
              <MobPct label="B" solved={m.B?.solved} />
              <MobQ q={m.qOverall} done={m.axesDone} total={m.axesTotal} />
              <span style={{ color: 'var(--ink-400)', fontSize: 19, lineHeight: 1 }}>›</span>
            </div>}
          </ListRow>
        ))}
      </div>
    );
  }

  const gap = columns ? 12 : 18;
  const grid = columns ? '34px minmax(236px,1fr) ' + columns.map(c => c.width).join(' ') + ' 74px' : '44px minmax(160px,1.3fr) minmax(130px,1fr) minmax(130px,1fr) 104px';
  return (
    <TableScroll minWidth={columns ? 990 : 680}>
      <div style={{ display: 'grid', gridTemplateColumns: grid, gap, alignItems: 'center', padding: '0 20px', height: 40, background: 'var(--surface-sunken)', borderBottom: '1px solid var(--line)', ...headStick }}>
        {columns ? <><Hint style={colHead()} text={tips.rank}>#</Hint><Hint style={colHead()} text={tips.model}>модель</Hint></> :
          <><span style={colHead()}>#</span><span style={colHead()}>модель</span></>}
        {columns ? <>
          {columns.map(c => sortHead(c.key, c.label))}
          {sortHead('qOverall', 'Балл Q')}
        </> : <>
        <span style={colHead()}>алгоритмика</span><span style={colHead()}>платформенные</span>
        <span style={colHead({ textAlign: 'right' })}>балл Q</span>
        </>}
      </div>
      {rows.map((m, i) => (
        <ListRow key={m.id} grid={grid} i={i} top={rankOf(m, i) === 1} gap={gap}
          label={navigate ? `Открыть карточку модели ${m.name}` : undefined} onClick={navigate && (() => navigate('model', m.id))}>
          <RankBadge rank={rankOf(m, i)} />
          {identity(m)}
          {columns ? <>
            {metrics(m)}
            <QCell q={m.qOverall} />
          </> : <>
          <SolvedStat solved={m.A?.solved} />
          <SolvedStat solved={m.B?.solved} />
          <div style={{ display: 'flex', justifyContent: 'flex-end' }}><QStat q={m.qOverall} done={m.axesDone} total={m.axesTotal} /></div>
          </>}
        </ListRow>
      ))}
    </TableScroll>
  );
}

/* ===================== вид: Где ломается (воронка) ===================== */
export function OutcomeBar({ f }) {
  if (!f?.n) return null;
  return (
    <div style={{ display: 'flex', width: '100%', height: 16, borderRadius: 'var(--radius-pill)', overflow: 'hidden', background: 'var(--track-bg)', border: '1px solid var(--line)' }}>
      {BUCKETS.map(([k, c]) => { const w = (f.buckets[k] || 0) / f.n * 100; return w ? <div key={k} title={`${k}: ${f.buckets[k]} из ${f.n}`} style={{ width: `${w}%`, background: c }} /> : null; })}
    </div>
  );
}
export function FunnelView({ cat, models, navigate, rankSource }) {
  const solvedPct = s => !models[0]?.slug ? Math.round((s || 0) * 100) : Math.round((s || 0) * 1000) / 10;
  // фильтр вида: клик по исходу в легенде — модели, у которых этот исход ЕСТЬ (хоть раз),
  // отсортированные по его доле (худшие сверху); повторный клик снимает фильтр.
  // Не «главный исход»: неверные ответы размазаны понемногу и главными почти не бывают —
  // чип с нулём выглядел бы сломанным при жёлтых сегментах в барах.
  const [selBucket, setSelBucket] = React.useState(null);
  const isMobile = useIsMobile();
  const bySolved = (a, b) => (b[cat].solved ?? -1) - (a[cat].solved ?? -1);
  const share = (m, k) => { const f = m[cat].funnel; return (f.buckets[k] || 0) / f.n; };
  const all = models.filter((m) => m[cat]?.funnel?.n).sort(bySolved);
  const rows = selBucket
    ? all.filter((m) => share(m, selBucket) > 0).sort((a, b) => share(b, selBucket) - share(a, selBucket))
    : all;
  // ранг — по полному зачёту вида (rankSource), фильтры не перенумеровывают места
  const rankMap = {};
  [...(rankSource || models)].filter((m) => m[cat]?.funnel?.n).sort(bySolved).forEach((m, i) => { rankMap[m.id] = i + 1; });
  const domCount = {};
  for (const [k] of BUCKETS) domCount[k] = all.filter((m) => share(m, k) > 0).length;
  const grid = '44px minmax(150px,1fr) 66px minmax(200px,1.5fr) minmax(140px,0.9fr)';
  if (!all.length) return <EmptyNote />;
  const legend = (
    <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center', marginBottom: 14 }}>
      {BUCKETS.map(([k, c]) => {
        const on = selBucket === k;
        return (
          <button key={k} onClick={() => setSelBucket(on ? null : k)} aria-pressed={on}
            style={{ display: 'inline-flex', alignItems: 'center', gap: 7, padding: '4px 10px', borderRadius: 'var(--radius-pill)', cursor: 'pointer',
              border: `1px solid ${on ? c : 'var(--line)'}`, background: on ? `color-mix(in srgb, ${c} 14%, transparent)` : 'transparent',
              fontFamily: 'var(--font-mono)', fontSize: 12, color: on ? 'var(--ink-100)' : 'var(--ink-300)' }}>
            <span style={{ width: 9, height: 9, borderRadius: 3, background: c }} />{k}
            <span style={{ color: 'var(--ink-400)', fontSize: 10.5 }}>{domCount[k] || 0}</span>
          </button>
        );
      })}
    </div>
  );

  if (isMobile) {
    // мобила: без горизонтального скролла — ранг + модель + % решено, воронка на всю ширину под именем
    return (
      <>
        {legend}
        {!rows.length ? <EmptyNote /> : (
          <div>
            {rows.map((m, i) => {
              const f = m[cat].funnel;
              const pct = solvedPct(m[cat].solved);
              const rk = rankMap[m.id] ?? i + 1;
              return (
                <ListRow key={m.id} grid="26px 1fr auto" gap={9} pad="11px 12px" i={i} top={rk === 1} onClick={navigate && (() => navigate('model', m.id))}>
                  <RankBadge rank={rk} size={26} />
                  <div style={{ minWidth: 0 }}>
                    <Identity m={m} size={30} gap={9} wrap nameSize={14} />
                    <div style={{ marginTop: 7 }}><OutcomeBar f={f} /></div>
                    {f.cause && (
                      <div style={{ marginTop: 5, fontFamily: 'var(--font-mono)', fontSize: 10.5, color: 'var(--ink-400)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {f.cause[0]} ×{f.cause[1]}
                      </div>
                    )}
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                    <span style={{ fontFamily: 'var(--font-mono)', fontVariantNumeric: 'tabular-nums', fontSize: 15, fontWeight: 700, color: pct === 0 ? 'var(--ink-400)' : 'var(--ink-100)' }}>{pct}%</span>
                    {navigate && <span style={{ color: 'var(--ink-400)', fontSize: 19, lineHeight: 1 }}>›</span>}
                  </div>
                </ListRow>
              );
            })}
          </div>
        )}
      </>
    );
  }

  return (
    <>
      {legend}
      {!rows.length ? <EmptyNote /> : (
      <TableScroll minWidth={680}>
        <div style={{ display: 'grid', gridTemplateColumns: grid, gap: 18, alignItems: 'center', padding: '0 20px', height: 40, background: 'var(--surface-sunken)', borderBottom: '1px solid var(--line)', ...headStick }}>
          <span style={colHead()}>#</span><span style={colHead()}>модель</span><span style={colHead({ textAlign: 'right' })}>решено</span><span style={colHead()}>исход всех попыток</span><span style={colHead()}>частая поломка</span>
        </div>
        {rows.map((m, i) => {
          const f = m[cat].funnel;
          const pct = solvedPct(m[cat].solved);
          const rk = rankMap[m.id] ?? i + 1;
          return (
            <ListRow key={m.id} grid={grid} i={i} top={rk === 1} label={navigate && `Открыть карточку модели ${m.name}`} onClick={navigate && (() => navigate('model', m.id))}>
              <RankBadge rank={rk} />
              <Identity m={m} openHint={!!navigate} />
              <span style={{ textAlign: 'right', fontFamily: 'var(--font-mono)', fontVariantNumeric: 'tabular-nums', fontSize: 19, fontWeight: 700, letterSpacing: '-0.01em', color: pct === 0 ? 'var(--ink-400)' : 'var(--ink-100)' }}>{pct}%</span>
              <OutcomeBar f={f} />
              <div>{f.cause ? <Badge tone={pct === 0 ? 'unproven' : 'neutral'} dot={false} size="sm" style={{ maxWidth: '100%' }}><span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{f.cause[0]} ×{f.cause[1]}</span></Badge> : <span style={{ color: 'var(--ink-400)', fontFamily: 'var(--font-mono)', fontSize: 12 }}>—</span>}</div>
            </ListRow>
          );
        })}
      </TableScroll>
      )}
    </>
  );
}

/* ===================== вид: Профиль (непрерывная теплокарта) ===================== */
export function ProfileView({ cat, models, cols, labels, navigate }) {
  const isMobile = useIsMobile();
  const qKey = cat === 'A' ? 'qA' : 'qB';
  const axis = cat === 'A' ? 'm' : 'p';
  const rows = models.filter((m) => m[qKey] != null && m[cat]?.profile).sort((a, b) => compareRank(a, b, cat));
  if (!cols.length) return <p style={{ color: 'var(--ink-400)', fontFamily: 'var(--font-mono)', fontSize: 13 }}>нет тегов с достаточным числом задач.</p>;
  if (!rows.length) return <EmptyNote />;
  const heat = (v) => v == null
    ? { background: 'transparent', color: 'var(--ink-400)' }
    : { background: `color-mix(in srgb, var(--axis-${axis}) ${Math.round(10 + (v / 10) * 36)}%, transparent)`, color: v >= 4 ? 'var(--ink-100)' : 'var(--ink-300)' };

  if (isMobile) {
    // мобила: сетка не влезает — карточка на модель, теги с баллами чипами (та же тепловая подсветка)
    return (
      <div>
        {rows.map((m, i) => (
          <ListRow key={m.id} grid="1fr auto" gap={9} pad="11px 12px" i={i} top={i === 0} onClick={navigate && (() => navigate('model', m.id))}>
            <div style={{ minWidth: 0 }}>
              <Identity m={m} size={30} gap={9} wrap nameSize={14} />
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5, marginTop: 7 }}>
                {cols.map((c) => {
                  const v = m[cat].profile[c]?.value;
                  const st = heat(v);
                  const { n, total } = m[cat].profile[c] || {};
                  return (
                    <span key={c} style={{ display: 'inline-flex', alignItems: 'center', gap: 5, padding: '3px 8px', borderRadius: 'var(--radius-sm)', border: '1px solid var(--line)', fontFamily: 'var(--font-mono)', fontSize: 11, background: st.background }}>
                      <span style={{ color: 'var(--ink-300)' }}>{labels[c] || c}</span>
                      <span style={{ fontWeight: 700, fontVariantNumeric: 'tabular-nums', color: st.color }}>{v != null ? v.toFixed(1) : '—'}{total != null && <small className="bank11-coverage"> {n}/{total}</small>}</span>
                    </span>
                  );
                })}
              </div>
            </div>
            {navigate && <span style={{ color: 'var(--ink-400)', fontSize: 19, lineHeight: 1 }}>›</span>}
          </ListRow>
        ))}
      </div>
    );
  }

  const grid = `minmax(180px,1.4fr) ${cols.map(() => 'minmax(64px,1fr)').join(' ')}`;
  return (
    <>
      <div style={{ ...card, overflowX: 'auto' }}>
        <div style={{ display: 'grid', gridTemplateColumns: grid, alignItems: 'center', background: 'var(--surface-sunken)', borderBottom: '1px solid var(--line)' }}>
          <span style={{ ...colHead(), padding: '12px 20px', ...stickyLeft('var(--surface-sunken)'), zIndex: 2 }}>модель</span>
          {cols.map((c) => <span key={c} style={{ padding: '10px 6px', display: 'grid', placeItems: 'center' }}><Tag color={cat === 'A' ? 'm' : 'p'}>{labels[c] || c}</Tag></span>)}
        </div>
        {rows.map((m, i) => (
          <div key={m.id} onClick={navigate && (() => navigate('model', m.id))}
            style={{ display: 'grid', gridTemplateColumns: grid, alignItems: 'stretch', borderTop: '1px solid var(--line)', cursor: navigate ? 'pointer' : 'default', background: i === 0 ? 'var(--top-tint)' : 'transparent' }}
            onMouseEnter={(e) => (e.currentTarget.style.background = 'var(--hover-overlay)')}
            onMouseLeave={(e) => (e.currentTarget.style.background = i === 0 ? 'var(--top-tint)' : 'transparent')}>
            <div style={{ padding: '10px 20px', ...stickyLeft(i === 0 ? 'var(--top-tint)' : 'var(--surface)') }}><Identity m={m} size={30} /></div>
            {cols.map((c) => {
              const v = m[cat].profile[c]?.value;
              const st = heat(v);
              const { n, total } = m[cat].profile[c] || {};
              return <span key={c} style={{ margin: 5, borderRadius: 'var(--radius-sm)', display: 'grid', placeItems: 'center', fontFamily: 'var(--font-mono)', fontVariantNumeric: 'tabular-nums', fontSize: 14, fontWeight: 600, ...st }}>{v != null ? v.toFixed(1) : '—'}{total != null && <small className="bank11-coverage"> {n}/{total}</small>}</span>;
            })}
          </div>
        ))}
      </div>
    </>
  );
}

const summaryColumns = columns11(ScoreCell);

/* ===================== экран ===================== */
export function LeaderboardScreen({ navigate = () => {}, models = [], meta = {} }) {
  const isMobile = useIsMobile();
  const bank = meta.bankReleases.find(r => r.version === '1.1');
  const [next, setNext] = React.useState(bank.current);
  const count11 = bank.open + bank.closed;
  const rows11 = meta.summary11;
  // Исторический счётчик 1.0 уже включает расходы на сохранённые прогоны.
  const historical = meta.usage?.billing?.approx_tokens;
  const usage10 = Number.isFinite(historical)
    ? { tokens: historical, historical: true, attempts: 0, measured: 0 }
    : meta.usage?.saved ?? { tokens: 0, measured: 0, attempts: meta.gens };
  const usage11 = rows11.reduce((sum, row) => {
    sum.attempts += row.attempts;
    if (Number.isSafeInteger(row.tokens) && row.tokens >= 0) {
      sum.tokens += row.tokens;
      sum.measured += row.attempts;
    }
    return sum;
  }, { tokens: 0, measured: 0, attempts: 0 });
  const combined = {
    historical: usage10.historical,
    attempts: usage10.attempts + usage11.attempts,
    measured: usage10.measured + usage11.measured,
    tokens: usage10.tokens + usage11.tokens,
  };
  const ranks11 = Object.fromEntries(rows11.map(m => [m.id, m.rank]));
  const summary11 = useLeaderFilters(rows11, { showPrice: false });
  React.useEffect(() => {
    const sync = () => {
      const url = new URL(location.href);
      const key = url.searchParams.get('bank');
      const chosen = meta.bankReleases.find(r => r.version === key || r.id === key);
      const release = chosen ?? meta.bankReleases.find(r => r.current);
      if (!chosen && release) {
        url.searchParams.set('bank', release.version);
        history.replaceState(history.state, '', url);
      }
      setNext(release?.id === bank.id);
    };
    sync();
    window.addEventListener('popstate', sync);
    return () => window.removeEventListener('popstate', sync);
  }, [bank, meta.bankReleases]);
  const select = value => {
    if (value === next) return;
    const url = new URL(location.href);
    url.searchParams.set('bank', value ? '1.1' : '1.0');
    history.pushState(null, '', url);
    setNext(value);
    window.dispatchEvent(new Event('prism-bankchange'));
  };
  const [view, setView] = React.useState('summary');
  const [sub, setSub] = React.useState('overall');
  const [scoreScope, setScoreScope] = React.useState('all'); // охват таблицы баллов A/B: по умолчанию ВСЕ
  const cols = meta.profileCols || { A: [], B: [] };
  const labels = meta.tagLabels || {};
  const totalTasks = (meta.tasksA || 0) + (meta.tasksB || 0);
  const SUBS = [{ key: 'overall', label: 'Баллы' }, { key: 'funnel', label: 'Где ломается' }, { key: 'profile', label: 'Профиль' }, { key: 'charts', label: 'График' }];

  const { filtered, filters } = useLeaderFilters(models);

  // сводка: сортировка по средней доле решённых A/B; ранги — по полному зачёту
  // единый сквозной рейтинг — по среднему баллу Q (SMOP). Тот же ключ ранжирует карточку модели.
  const sumRanks = React.useMemo(() => {
    const r = {};
    [...models].sort((a, b) => compareRank(a, b)).forEach((m, i) => { r[m.id] = i + 1; });
    return r;
  }, [models]);
  // баллы A/B: сортировка по Q; полный список — источник рангов, фильтрованный — строки
  const qKey = view === 'A' ? 'qA' : 'qB';
  const scoreAll = React.useMemo(() => models.filter((m) => m[qKey] != null && m[view]).sort((a, b) => compareRank(a, b, view)), [models, qKey, view]);
  const scoreFiltered = React.useMemo(() => filtered.filter((m) => m[qKey] != null && m[view]).sort((a, b) => compareRank(a, b, view)), [filtered, qKey, view]);
  const scoreShown = scoreScope === 'all' ? scoreFiltered : scoreFiltered.slice(0, 10);

  return (
    <main style={{ maxWidth: 'var(--container)', margin: '0 auto', padding: '0 24px 96px' }}>
      <section style={{ paddingTop: isMobile ? 22 : 40, paddingBottom: isMobile ? 14 : 24 }}>
        <div className="leader-intro">
        <div style={{ minWidth: 0 }}>
        <h1 style={{ margin: 0, fontFamily: 'var(--font-mono)', fontSize: isMobile ? 18 : 22, fontWeight: 600, color: 'var(--ink-100)', letterSpacing: '-0.01em', lineHeight: 1.25 }}>
          <span className="brand-wordmark">prism</span> <span style={{ color: 'var(--ink-400)', fontWeight: 400 }}>— многомерная оценка ИИ в разработке 1С</span>
        </h1>
        <p style={{ margin: isMobile ? '9px 0 0' : '12px 0 0', fontSize: isMobile ? 13.5 : 14.5, color: 'var(--ink-300)', maxWidth: 720, lineHeight: isMobile ? 1.5 : 1.6, textAlign: isMobile ? 'justify' : 'left', hyphens: isMobile ? 'auto' : 'manual' }}>
          <span style={{ color: 'var(--ink-100)' }}>Открытый исполняемый бенчмарк и исследовательская платформа</span> для оценки возможностей языковых моделей и ИИ-агентов в разработке на платформе «1С:Предприятие 8».
        </p>
        <p style={{ margin: isMobile ? '7px 0 0' : '9px 0 0', fontSize: isMobile ? 13.5 : 14.5, color: 'var(--ink-300)', maxWidth: 720, lineHeight: isMobile ? 1.5 : 1.6, textAlign: isMobile ? 'justify' : 'left', hyphens: isMobile ? 'auto' : 'manual' }}>
          PRISM компилирует и исполняет сгенерированный код в изолированной среде. Решения проходят скрытые функциональные и нагрузочные тесты и оцениваются по <span style={{ color: 'var(--ink-100)' }}>четырём осям SMOP</span> — синтаксис, семантика, оптимальность и платформа. Результаты проверок формируют многомерный профиль каждой модели и её итоговый балл Q.
        </p>
        <nav className="lb-intro-links" aria-label="Подробнее о PRISM">
          <a href={`${BASE}about/`}>О проекте</a>
          <a href={`${BASE}research/`}>Исследования</a>
          <a href={`${meta.repo.url}/blob/main/CONTRIBUTING.md`} target="_blank" rel="noopener noreferrer">Участие</a>
        </nav>
        </div>
        <SupportCard />
        </div>

        <div className="lb-badges" role="group" aria-label="Проект PRISM">
          <Shield label="версия" value={`v${meta.version || '—'}`} tone="brand" />
          <Shield label="лицензия" value="MIT" />
          <Shield label="выпусков" value={meta.bankReleases.length} />
          <Shield label="задач всего" value={meta.bankReleases.reduce((n,r) => n + r.open + r.closed, 0)} />
          <Shield label="генераций всего" value={meta.gens + usage11.attempts} />
          <TokenBadge total usage={combined} />
        </div>
        <div className="lb-badges" role="group" aria-label="Выбранный выпуск">
          <Shield label="банк" value={next ? 'PRISM-1.1' : 'PRISM-1.0'} tone="brand" />
          <Shield label="задач" value={next ? count11 : totalTasks} />
          {next && <>
            <Shield label="открытых" value={bank.open} />
            <Shield label="закрытых" value={bank.closed} />
          </>}
          <Shield label="тест-кейсов" value={(next ? meta.cases11 : meta.cases) ?? '—'} />
          <Shield label="генераций"
            value={next ? rows11.reduce((n,m) => n + m.attempts, 0) : meta.gens} />
          <TokenBadge usage={next ? usage11 : usage10} />
          <Shield label="моделей"
            value={next ? rows11.length : meta.models} />
        </div>
        <WhatsNew entries={meta.changelog || []} releases={meta.releases || []} />
        <div style={{ marginTop: 16, maxWidth: 720 }}><QuickStart repo={meta.repo} /></div>
      </section>

      <BankSwitch releases={meta.bankReleases} active={next} select={select} />
      {next ? <section className="bank11-summary" aria-label="Сводка PRISM-1.1">
        {rows11.length ? <>
          {summary11.filters}
          <SummaryView models={summary11.filtered} ranks={ranks11} columns={summaryColumns}
            meta={{version: bank.version, tasks: count11}} />
        </> : <p className="bank11-note">Проверенные результаты пока не опубликованы.</p>}
      </section> : <>

      <LeaderTabs>
        <Tab label="Сводка" short="Сводка" sub="кто лучше в целом" compact={isMobile} active={view === 'summary'} onClick={() => setView('summary')} />
        <Tab label="Категория A" short="Кат. A" sub="алгоритмика" compact={isMobile} active={view === 'A'} onClick={() => setView('A')} />
        <Tab label="Категория B" short="Кат. B" sub="платформенные" compact={isMobile} active={view === 'B'} onClick={() => setView('B')} />
        <Tab label="Экономика" short="Эконом." sub="качество ↔ цена" compact={isMobile} active={view === 'econ'} onClick={() => setView('econ')} />
      </LeaderTabs>

      {filters}

      {view === 'econ' && (filtered.length ? <EconomyView models={filtered} navigate={navigate} meta={meta} /> : <EmptyNote />)}

      {view === 'summary' && <SummaryView models={filtered} navigate={navigate} ranks={sumRanks} meta={meta} />}

      {(view === 'A' || view === 'B') && (
        <>
          <div style={{ marginBottom: 16 }}><Segmented items={SUBS} value={sub} onChange={setSub} /></div>
          {sub === 'overall' && <p style={{ margin: '0 0 14px', fontSize: 13, color: 'var(--ink-400)', lineHeight: 1.5 }}>{view === 'A' ? `${meta.tasksA || 0} алгоритмических задач` : `${meta.tasksB || 0} платформенных задач`}. Q — средний балл по осям. ± — погрешность оценки (95% доверительный интервал). O считается только на задачах, где код дошёл до замера: если таких меньше половины, значение приглушено и подписано покрытием (например 4/20) — сравнивать его с полноценно измеренными нельзя.</p>}
          {sub === 'overall' && <TableExport scope={scoreScope} setScope={setScoreScope} count={scoreFiltered.length} name={`prism_scores_${view}_${scoreScope}`}
            render={(ref, C) => <ScoresTableSvg svgRef={ref} cat={view} rows={scoreShown} meta={meta} C={C} />} />}
          {sub === 'overall' && <OverallTable cat={view} models={scoreShown} rankSource={scoreAll} navigate={navigate} />}
          {sub === 'funnel' && <p style={{ margin: '0 0 14px', fontSize: 13, color: 'var(--ink-400)', lineHeight: 1.5 }}>На чём именно спотыкается модель: каждая из {view === 'A' ? (meta.tasksA || 0) : (meta.tasksB || 0)} задач попадает в один исход — код не компилируется, упал при выполнении, отработал но дал неверный ответ, решено. Строки отсортированы по доле решённых; клик по исходу в легенде оставит модели, у которых он есть.</p>}
          {sub === 'funnel' && <FunnelView cat={view} models={filtered} rankSource={models} navigate={navigate} />}
          {sub === 'profile' && <p style={{ margin: '0 0 14px', fontSize: 13, color: 'var(--ink-400)', lineHeight: 1.5 }}>Средний балл {view === 'A' ? 'M (смысл)' : 'P (платформа)'} по темам задач — где у модели провал, а где сильная сторона. В колонках только темы, набравшие достаточно задач; насыщенность клетки = балл, прочерк — тема этой модели не попадалась.</p>}
          {sub === 'profile' && <ProfileView cat={view} models={filtered} cols={cols[view]} labels={labels} navigate={navigate} />}
          {sub === 'charts' && <p style={{ margin: '0 0 14px', fontSize: 13, color: 'var(--ink-400)', lineHeight: 1.5 }}>Те же баллы картинкой: радар сравнивает форму по осям SMOP, рейтинг — общий балл Q, «оси SMOP» разбирают его по S · M · O{view === 'B' ? ' · P' : ''}. Охват задаётся ниже, вид скачивается в SVG или PNG.</p>}
          {sub === 'charts' && (filtered.length ? <LeaderChart key={view} cat={view} models={filtered} meta={meta} navigate={navigate} /> : <EmptyNote />)}
        </>
      )}
      </>}
    </main>
  );
}
