/* Карточка модели и загрузка решений PRISM-1.0. */
import React from 'react';
import { compareRank } from '../../lib/modelRank.js';
import { ModelDetailLayout } from '../prism/ModelLayout.jsx';
import { VendorLogo } from '../prism/VendorLogo.jsx';
import { CategoryPanel, FunnelPanel, SkillPanel } from '../prism/ModelPanels.jsx';
import { CodePane, PaneHead, TaskItem, MobileTaskPicker } from '../prism/SolutionPane.jsx';
import { NarrativeCard } from '../prism/NarrativeCard.jsx';
import { ModelCardExport } from '../prism/LeaderChart.jsx';
import { useIsMobile } from '../../lib/useMediaQuery.js';

const BASE = import.meta.env.BASE_URL;

// лёгкий загрузчик файла генераций модели (кэш в рамках жизни компонента)
function useGen(id) {
  const [gen, setGen] = React.useState(null);
  const [err, setErr] = React.useState(false);
  React.useEffect(() => {
    if (!id) { setGen(null); setErr(false); return; }
    let alive = true; setGen(null); setErr(false);
    fetch(`${BASE}data/gen/${id}.json`).then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((g) => { if (alive) setGen(g); }).catch(() => { if (alive) setErr(true); });
    return () => { alive = false; };
  }, [id]);
  return [gen, err];
}

// мобила: кастомная выпадашка «сравнить с» во всю ширину (нативный select узкий + уродлив в открытии)
function MobileComparePicker({ others, cmpId, setCmpId, cmpModel }) {
  const [open, setOpen] = React.useState(false);
  const rowStyle = (active) => ({ width: '100%', display: 'flex', alignItems: 'center', gap: 9, padding: '9px 12px', cursor: 'pointer', border: 'none', textAlign: 'left', background: active ? 'var(--surface-raised)' : 'transparent', borderLeft: `2px solid ${active ? 'var(--brand)' : 'transparent'}` });
  return (
    <div style={{ position: 'relative', marginBottom: 14 }}>
      <div style={{ fontFamily: 'var(--font-mono)', fontSize: 11.5, color: 'var(--ink-400)', marginBottom: 6 }}>сравнить с{cmpId ? ' · задача одна, код ниже' : ''}</div>
      <button aria-expanded={open} onClick={() => setOpen((o) => !o)}
        style={{ width: '100%', display: 'flex', alignItems: 'center', gap: 9, padding: '10px 12px', cursor: 'pointer', textAlign: 'left',
          background: 'var(--surface-sunken)', border: `1px solid ${open ? 'var(--brand)' : 'var(--line)'}`, borderRadius: 'var(--radius-sm)' }}>
        {cmpModel && <VendorLogo vendor={cmpModel.vendor} name={cmpModel.name} size={20} />}
        <span style={{ flex: 1, minWidth: 0, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', fontSize: 13, color: cmpModel ? 'var(--ink-100)' : 'var(--ink-400)' }}>{cmpModel ? cmpModel.name : '— одна модель —'}</span>
        <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--ink-400)', flex: 'none', transform: open ? 'rotate(180deg)' : 'none', transition: 'transform var(--dur-fast) var(--ease)' }}>▾</span>
      </button>
      {open && (
        <>
          <div onClick={() => setOpen(false)} style={{ position: 'fixed', inset: 0, zIndex: 19 }} />
          <div style={{ position: 'absolute', top: 'calc(100% + 4px)', left: 0, right: 0, zIndex: 20, maxHeight: 340, overflowY: 'auto',
            background: 'var(--surface)', border: '1px solid var(--line)', borderRadius: 'var(--radius-lg)', boxShadow: '0 12px 32px rgba(0,0,0,0.4)' }}>
            <button onClick={() => { setCmpId(''); setOpen(false); }} style={rowStyle(!cmpId)}>
              <span style={{ width: 20, flex: 'none' }} />
              <span style={{ fontSize: 13, color: 'var(--ink-400)' }}>— одна модель —</span>
            </button>
            {others.map((o) => (
              <button key={o.id} onClick={() => { setCmpId(o.id); setOpen(false); }} style={rowStyle(cmpId === o.id)}>
                <VendorLogo vendor={o.vendor} name={o.name} size={20} />
                <span style={{ flex: 1, minWidth: 0, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', fontSize: 13, color: 'var(--ink-100)' }}>{o.name}</span>
              </button>
            ))}
          </div>
        </>
      )}
    </div>
  );
}

function GenerationsBrowser({ modelId, modelName, models = [] }) {
  const isMobile = useIsMobile();
  const [info, setInfo] = React.useState({});
  const [sel, setSel] = React.useState(null);
  const [cmpId, setCmpId] = React.useState('');
  const [gen, err] = useGen(modelId);
  const [genB, errB] = useGen(cmpId || null);

  React.useEffect(() => {
    let alive = true;
    fetch(`${BASE}data/tasks.json`).then((r) => (r.ok ? r.json() : {})).catch(() => ({}))
      .then((ti) => { if (alive) setInfo(ti); });
    return () => { alive = false; };
  }, []);
  React.useEffect(() => { if (gen && sel == null) setSel(gen.tasks[0]?.taskId ?? null); }, [gen]);

  if (err) return <p style={{ color: 'var(--ink-400)', fontFamily: 'var(--font-mono)', fontSize: 13 }}>генерации не найдены.</p>;
  if (!gen) return <p style={{ color: 'var(--ink-400)', fontFamily: 'var(--font-mono)', fontSize: 13 }}>загрузка генераций…</p>;

  const groups = [['A', 'категория A · алгоритмика'], ['B', 'категория B · платформа']];
  const current = gen.tasks.find((t) => t.taskId === sel);
  const currentB = genB?.tasks.find((t) => t.taskId === sel);
  const cmpModel = models.find((x) => x.id === cmpId);
  const meVendor = models.find((x) => x.id === modelId)?.vendor;
  const others = models.filter((x) => x.id !== modelId);

  const selectStyle = { background: 'var(--surface-sunken)', color: 'var(--ink-200)', border: '1px solid var(--line)', borderRadius: 'var(--radius-sm)', padding: '6px 10px', fontFamily: 'var(--font-mono)', fontSize: 12.5, cursor: 'pointer' };

  return (
    <div style={{ display: 'grid', gridTemplateColumns: isMobile ? '1fr' : 'minmax(220px, 300px) 1fr', gap: isMobile ? 10 : 20, alignItems: 'start' }}>
      {isMobile ? (
        <MobileTaskPicker gen={gen} groups={groups} sel={sel} setSel={setSel} current={current} />
      ) : (
        <div style={{ border: '1px solid var(--line)', borderRadius: 'var(--radius-lg)', overflowY: 'auto', overflowX: 'hidden', position: 'sticky', top: 76, maxHeight: 'calc(100vh - 96px)' }}>
          {groups.map(([cat, label]) => {
            const items = gen.tasks.filter((t) => t.category === cat);
            if (!items.length) return null;
            return (
              <div key={cat}>
                <div className="prism-eyebrow" style={{ padding: '10px 12px 6px', borderBottom: '1px solid var(--line)', background: 'var(--surface-sunken)', position: 'sticky', top: 0, zIndex: 1 }}>{label}</div>
                {items.map((t) => <TaskItem key={t.taskId} t={t} active={t.taskId === sel} onClick={() => setSel(t.taskId)} />)}
              </div>
            );
          })}
        </div>
      )}

      <div style={{ minWidth: 0 }}>
        {/* выбор второй модели для сравнения бок-о-бок */}
        {isMobile ? (
          <MobileComparePicker others={others} cmpId={cmpId} setCmpId={setCmpId} cmpModel={cmpModel} />
        ) : (
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 14, flexWrap: 'wrap' }}>
            <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11.5, color: 'var(--ink-400)' }}>сравнить с</span>
            <select value={cmpId} onChange={(e) => setCmpId(e.target.value)} style={selectStyle}>
              <option value="">— одна модель —</option>
              {others.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
            </select>
            {cmpId && <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11.5, color: 'var(--ink-400)' }}>задача одна, код — рядом</span>}
          </div>
        )}

        {cmpId ? (
          <div style={{ display: 'grid', gridTemplateColumns: isMobile ? '1fr' : 'repeat(auto-fit, minmax(330px, 1fr))', gap: 16, alignItems: 'start' }}>
            <div style={{ minWidth: 0 }}>
              <PaneHead name={modelName} vendor={meVendor} />
              {current && <CodePane key={`a-${current.taskId}`} task={current} info={info[current.taskId] || {}} />}
            </div>
            <div style={{ minWidth: 0 }}>
              <PaneHead name={cmpModel?.name || '—'} vendor={cmpModel?.vendor} onClose={() => setCmpId('')} />
              {errB
                ? <p style={{ color: 'var(--ink-400)', fontFamily: 'var(--font-mono)', fontSize: 13 }}>генерации не найдены.</p>
                : !genB
                  ? <p style={{ color: 'var(--ink-400)', fontFamily: 'var(--font-mono)', fontSize: 13 }}>загрузка…</p>
                  : currentB
                    ? <CodePane key={`b-${currentB.taskId}`} task={currentB} info={info[currentB.taskId] || {}} />
                    : <p style={{ color: 'var(--ink-400)', fontFamily: 'var(--font-mono)', fontSize: 13, padding: 16 }}>нет этой задачи у модели.</p>}
            </div>
          </div>
        ) : (
          current && <CodePane key={current.taskId} task={current} info={info[current.taskId] || {}} />
        )}
      </div>
    </div>
  );
}

export function ModelDetailScreen({ modelId, models = [], meta = {}, navigate = () => {} }) {
  const isMobile = useIsMobile();
  const ranked = React.useMemo(() => models.filter((x) => x.qOverall != null).sort((a, b) => compareRank(a, b)), [models]);
  const m = models.find((x) => x.id === modelId);
  if (!m) return <main style={{ maxWidth: 'var(--container)', margin: '0 auto', padding: '40px 24px' }}><p>модель не найдена.</p></main>;
  const tagLabels = meta.tagLabels || {};
  const idx = ranked.findIndex((x) => x.id === modelId);
  return (
    <ModelDetailLayout model={m} ranked={ranked} idx={idx} navigate={navigate}
      exportControl={<ModelCardExport model={m} models={models} meta={meta} tagLabels={tagLabels} />}
      summary={<NarrativeCard model={m} models={models} tagLabels={tagLabels} />}>
      {/* Категории */}
      <section style={{ marginBottom: isMobile ? 24 : 36 }}>
        <h2 style={{ fontSize: 'var(--text-h3)', fontWeight: 600, color: 'var(--ink-100)', margin: '0 0 4px' }}>Оценка по категориям</h2>
        <p style={{ fontSize: isMobile ? 12 : 13, color: 'var(--ink-400)', margin: '0 0 14px', lineHeight: 1.5 }}>
          Балл <b style={{ color: 'var(--ink-200)' }}>Q</b> — среднее по осям метрики SMOP
          (шкала 0–10). Разбор по осям: S синтаксис · M логика · O оптимальность · P платформа 1С.
        </p>
        <div style={{ display: 'flex', flexDirection: isMobile ? 'column' : 'row', gap: isMobile ? 12 : 18, flexWrap: 'wrap' }}>
          <CategoryPanel title="Категория A · алгоритмика" sub="чистый код: расчёты, строки, коллекции" q={m.qA} scores={m.A} axisOrder={['S', 'M', 'O']} compact={isMobile} />
          <CategoryPanel title="Категория B · платформа" sub="запросы, регистры, метаданные 1С" q={m.qB} scores={m.B} axisOrder={['S', 'M', 'O', 'P']} compact={isMobile} />
        </div>
      </section>

      {/* Где ломается — воронка исходов модели по категориям */}
      {(m.A?.funnel?.n || m.B?.funnel?.n) && (
        <section style={{ marginBottom: isMobile ? 24 : 36 }}>
          <h2 style={{ fontSize: 'var(--text-h3)', fontWeight: 600, color: 'var(--ink-100)', margin: '0 0 4px' }}>Где ломается</h2>
          <p style={{ fontSize: isMobile ? 12 : 13, color: 'var(--ink-400)', margin: '0 0 14px', lineHeight: 1.5 }}>Из чего сложились все попытки модели: сколько задач решено полностью и на чём падают остальные — неверный ответ, ошибка выполнения или код не компилируется.</p>
          <div style={{ display: 'flex', flexDirection: isMobile ? 'column' : 'row', gap: isMobile ? 12 : 18, flexWrap: 'wrap' }}>
            <FunnelPanel title="Категория A · алгоритмика" sub={`${m.A?.funnel?.n || 0} задач`} funnel={m.A?.funnel} />
            <FunnelPanel title="Категория B · платформа" sub={`${m.B?.funnel?.n || 0} задач`} funnel={m.B?.funnel} />
          </div>
        </section>
      )}

      {/* Профиль навыков — балл модели по видам задач (тегам) */}
      {(m.A?.profile || m.B?.profile) && (
        <section style={{ marginBottom: isMobile ? 24 : 36 }}>
          <h2 style={{ fontSize: 'var(--text-h3)', fontWeight: 600, color: 'var(--ink-100)', margin: '0 0 4px' }}>Профиль навыков</h2>
          <p style={{ fontSize: isMobile ? 12 : 13, color: 'var(--ink-400)', margin: '0 0 14px', lineHeight: 1.5 }}>Средний балл по типам задач — видно, где модель сильна, а где проседает. В алгоритмике — по оси M (логика), в платформенных — по оси P (работа с 1С).</p>
          <div style={{ display: 'flex', flexDirection: isMobile ? 'column' : 'row', gap: isMobile ? 12 : 18, flexWrap: 'wrap' }}>
            <SkillPanel title="Категория A · алгоритмика" sub="по типам алгоритмов" profile={m.A?.profile} cols={(meta.profileCols || {}).A} labels={tagLabels} axis="A" />
            <SkillPanel title="Категория B · платформа" sub="по видам конструкций 1С" profile={m.B?.profile} cols={(meta.profileCols || {}).B} labels={tagLabels} axis="B" />
          </div>
        </section>
      )}

      {/* Браузер генераций */}
      <section style={{ paddingBottom: 8 }}>
        <h2 style={{ fontSize: 'var(--text-h3)', fontWeight: 600, color: 'var(--ink-100)', margin: '0 0 4px' }}>Что написала модель</h2>
        <p style={{ fontSize: isMobile ? 12 : 13, color: 'var(--ink-400)', margin: isMobile ? '0 0 12px' : '0 0 18px', lineHeight: 1.45 }}>Реальный код по каждой задаче — тот, что запускали против синтетической базы. {isMobile ? 'Выбери задачу — код появится ниже.' : 'Выбери задачу слева; можно поставить рядом вторую модель.'}</p>
        <GenerationsBrowser modelId={m.id} modelName={m.name} models={models} />
      </section>

    </ModelDetailLayout>
  );
}
