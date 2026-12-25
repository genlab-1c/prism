import React from 'react';
import { fieldsFor } from '../../lib/slices11.js';
import { Icon } from '../chrome/Chrome.jsx';
import { FilterDropdown } from '../chrome/FilterDropdown.jsx';
import { useIsMobile } from '../../lib/useMediaQuery.js';

const card = { background: 'var(--surface)', border: '1px solid var(--line)', borderRadius: 'var(--radius-lg)' };

/* ===================== фильтры лидерборда =====================
   Одна панель на все вкладки (Сводка · A · B · Экономика), состояние общее:
   настроил срез — и ходишь по вкладкам. Поиск + поставщики + цена + свежесть
   релиза + веса. Фильтры сужают список, но НЕ меняют ранги: место модели
   считается по полному зачёту (иначе «№1 среди Google» читался бы как №1
   лидерборда). */
const PRICE_BANDS = [
  { key: 'all', label: 'любая' },
  { key: 'lo', label: 'до 100 ₽/1M', test: (v) => v != null && v < 100 },
  { key: 'mid', label: '100–500 ₽/1M', test: (v) => v != null && v >= 100 && v <= 500 },
  { key: 'hi', label: 'дороже 500 ₽/1M', test: (v) => v != null && v > 500 },
];
const AGE_BANDS = [
  { key: 'all', label: 'любой давности' },
  { key: 'm3', label: 'последние 3 мес', months: 3 },
  { key: 'm6', label: 'последние 6 мес', months: 6 },
  { key: 'old', label: 'старше полугода' },
];
// weights из каталога: open — веса опубликованы, proprietary — закрытая модель
const WEIGHTS_BANDS = [
  { key: 'all', label: 'любые' },
  { key: 'open', label: 'открытые' },
  { key: 'proprietary', label: 'закрытые' },
];
// released из каталога: «2026-07-21» или «2026-04» (только месяц) → возраст в месяцах
const ageMonths = (released) => {
  const t = Date.parse(released.length === 7 ? `${released}-01` : released);
  return Number.isFinite(t) ? (Date.now() - t) / (30.44 * 24 * 3600e3) : null;
};
const inAgeBand = (band, released) => {
  if (band.key === 'all') return true;
  const a = ageMonths(released || '');
  if (a == null) return false; // дата неизвестна → в конкретный диапазон не попадает
  return band.months != null ? a <= band.months : a > 6;
};

// пустой результат фильтрации — один вид на все таблицы
export const EmptyNote = () => (
  <div style={{ ...card, padding: '30px 20px', textAlign: 'center', fontFamily: 'var(--font-mono)', fontSize: 12.5, color: 'var(--ink-400)' }}>
    под выбранные фильтры не попала ни одна модель
  </div>
);

function LeaderFilters({ extra, priceBands, models, q, setQ, vendors, setVendors, price, setPrice, age, setAge, weights, setWeights, shown, total }) {
  const isMobile = useIsMobile();
  const [open, setOpen] = React.useState(false); // мобила: селекты и поставщики спрятаны за кнопкой «фильтры»
  // поставщики из данных (не хардкод): по убыванию числа моделей
  const vendorList = React.useMemo(() => {
    const cnt = new Map();
    for (const m of models) if (m.family) cnt.set(m.family, (cnt.get(m.family) || 0) + 1);
    return [...cnt.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  }, [models]);
  const toggleVendor = (v) => setVendors((prev) => { const n = new Set(prev); if (n.has(v)) n.delete(v); else n.add(v); return n; });
  const activeCount = (extra?.count ?? 0) + (q.trim() ? 1 : 0) + (vendors.size ? 1 : 0) + (price !== 'all' ? 1 : 0) + (age !== 'all' ? 1 : 0) + (weights !== 'all' ? 1 : 0);
  const active = activeCount > 0;
  const countLabel = priceBands ? `${total} моделей` : new Intl.NumberFormat('ru-RU').format(total)
    + ' ' + ({ one:'модель', few:'модели', many:'моделей' }[new Intl.PluralRules('ru').select(total)] || 'моделей');
  const reset = () => { if (extra) return extra.reset(); setQ(''); setVendors(new Set()); setPrice('all'); setAge('all'); setWeights('all'); };

  const searchBox = (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 7, background: 'var(--surface-sunken)', border: '1px solid var(--line)', borderRadius: 'var(--radius-sm)', padding: '0 10px', height: 30, flex: '1 1 170px', maxWidth: isMobile ? 'none' : 250, minWidth: 0 }}>
      <Icon name="search" size={13} style={{ color: 'var(--ink-400)', flex: 'none' }} />
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="поиск модели…" aria-label="Поиск модели"
        style={{ background: 'none', border: 'none', outline: 'none', width: '100%', fontFamily: 'var(--font-mono)', fontSize: 12.5, color: 'var(--ink-100)' }} />
    </span>
  );
  const resetBtn = (
    <button onClick={reset} style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--brand)', fontFamily: 'var(--font-mono)', fontSize: 11.5, padding: 0, fontWeight: 600 }}>сбросить ✕</button>
  );
  const vendorChip = ([v, n]) => {
    const on = vendors.has(v);
    return (
      <button key={v} onClick={() => toggleVendor(v)} aria-pressed={on}
        style={{ display: 'inline-flex', alignItems: 'center', gap: 5, padding: '4px 10px', borderRadius: 'var(--radius-pill)', cursor: 'pointer', flex: 'none', whiteSpace: 'nowrap',
          border: `1px solid ${on ? 'var(--brand)' : 'var(--line)'}`,
          background: on ? 'color-mix(in srgb, var(--brand) 14%, transparent)' : 'var(--surface-sunken)',
          color: on ? 'var(--ink-100)' : 'var(--ink-300)', fontFamily: 'var(--font-mono)', fontSize: 11.5, fontWeight: on ? 600 : 500 }}>
        {v}<span style={{ color: 'var(--ink-400)', fontSize: 10.5 }}>{n}</span>
      </button>
    );
  };

  if (isMobile) {
    return (
      <div style={{ ...card, padding: '10px 12px', marginBottom: 14, display: 'flex', flexDirection: 'column', gap: 9 }}>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          {searchBox}
          <button onClick={() => setOpen((v) => !v)} aria-expanded={open}
            style={{ display: 'inline-flex', alignItems: 'center', gap: 6, height: 30, padding: '0 11px', flex: 'none', cursor: 'pointer',
              border: `1px solid ${active ? 'var(--brand)' : 'var(--line)'}`, borderRadius: 'var(--radius-sm)',
              background: open ? 'var(--surface-raised)' : 'var(--surface-sunken)',
              color: active ? 'var(--ink-100)' : 'var(--ink-300)', fontFamily: 'var(--font-mono)', fontSize: 12 }}>
            фильтры{activeCount - (q.trim() ? 1 : 0) > 0 ? <span style={{ color: 'var(--brand)', fontWeight: 700 }}>{activeCount - (q.trim() ? 1 : 0)}</span> : null}
            <Icon name={open ? 'arrowUp' : 'arrowDown'} size={12} />
          </button>
        </div>
        {open && (
          <>
            {priceBands && <FilterDropdown grow label="цена" value={price} onChange={setPrice} options={priceBands} />}
            <FilterDropdown grow label="релиз" value={age} onChange={setAge} options={AGE_BANDS} />
            <FilterDropdown grow label="веса" value={weights} onChange={setWeights} options={WEIGHTS_BANDS} />
            {extra?.primary}
            {extra?.advanced}
            {/* поставщики — одна строка с горизонтальной прокруткой, не съедают пол-экрана */}
            <div style={{ display: 'flex', gap: 6, alignItems: 'center', overflowX: 'auto', paddingBottom: 2, WebkitOverflowScrolling: 'touch' }}>
              {vendorList.map(vendorChip)}
            </div>
          </>
        )}
        {(active || open) && (
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', fontFamily: 'var(--font-mono)', fontSize: 11.5, color: 'var(--ink-400)' }}>
            <span>{active ? `${shown} из ${total}` : countLabel}</span>
            {active ? resetBtn : null}
          </div>
        )}
      </div>
    );
  }

  return (
    <div style={{ ...card, padding: '11px 14px', marginBottom: 14, display: 'flex', flexDirection: 'column', gap: 9 }}>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, alignItems: 'center' }}>
        {searchBox}
        {priceBands && <FilterDropdown label="цена" value={price} onChange={setPrice} options={priceBands} />}
        <FilterDropdown label="релиз" value={age} onChange={setAge} options={AGE_BANDS} />
        <FilterDropdown label="веса" value={weights} onChange={setWeights} options={WEIGHTS_BANDS} />
        {extra?.primary}
        <span style={{ marginLeft: 'auto', display: 'inline-flex', alignItems: 'center', gap: 10, fontFamily: 'var(--font-mono)', fontSize: 11.5, color: 'var(--ink-400)' }}>
          {active ? `${shown} из ${total}` : countLabel}
          {active ? resetBtn : null}
        </span>
      </div>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, alignItems: 'center' }}>
        <span style={{ fontFamily: 'var(--font-mono)', fontSize: 10.5, letterSpacing: '0.05em', textTransform: 'uppercase', color: 'var(--ink-400)', marginRight: 2 }}>поставщик</span>
        {vendorList.map(vendorChip)}
        {extra?.toggle}
      </div>
      {extra?.advanced}
    </div>
  );
}

export function useLeaderFilters(pool, { showPrice = true } = {}) {
  const priceBands = showPrice ? PRICE_BANDS : null;
  // общее состояние фильтров — одно на все вкладки: настроил срез и ходишь по видам
  const [fltQ, setFltQ] = React.useState('');
  const [fltVendors, setFltVendors] = React.useState(() => new Set());
  const [fltPrice, setFltPrice] = React.useState('all');
  const [fltAge, setFltAge] = React.useState('all');
  const [fltWeights, setFltWeights] = React.useState('all');
  const filtered = React.useMemo(() => {
    const query = fltQ.trim().toLowerCase();
    const price = priceBands?.find((b) => b.key === fltPrice);
    const age = AGE_BANDS.find((b) => b.key === fltAge) || AGE_BANDS[0];
    return pool.filter((m) =>
      (!query || `${m.name} ${m.family}`.toLowerCase().includes(query))
      && (!fltVendors.size || fltVendors.has(m.family))
      && (!price?.test || price.test(m.costRub))
      && inAgeBand(age, m.released)
      && (fltWeights === 'all' || m.weights === fltWeights));
  }, [pool, priceBands, fltQ, fltVendors, fltPrice, fltAge, fltWeights]);

  const filters = (<LeaderFilters priceBands={priceBands} models={pool} q={fltQ} setQ={setFltQ} vendors={fltVendors} setVendors={setFltVendors}
        price={fltPrice} setPrice={setFltPrice} age={fltAge} setAge={setFltAge}
        weights={fltWeights} setWeights={setFltWeights}
        shown={filtered.length} total={pool.length} />);
  return { filtered, filters };
}

// У 1.1 состояние фильтров доступно по ссылке. URL хранит только выбранные значения.
export function useBankSlice(pool) {
  const mobile = useIsMobile();
  const [expanded,expand] = React.useState(false);
  const fields = React.useMemo(()=>fieldsFor(pool),[pool]);
  const [state,setState] = React.useState({});
  React.useEffect(()=>{
    function read() {
      const params = new URLSearchParams(location.search);
      const next = {};
      for (const {key,options} of [...fields,{key:'age',options:AGE_BANDS},{key:'weights',options:WEIGHTS_BANDS}]) {
        const val=params.get(key);
        if (val && val!=='all' && options.some(o=>o.key===val)) next[key]=val;
      }
      next.model=params.get('model')||'';
      next.vendor=[...new Set(pool.map(m=>m.family))].filter(v=>params.getAll('vendor').includes(v));
      setState(next);
      expand(fields.slice(1).some(f=>next[f.key]));
    }
    read();
    window.addEventListener('popstate',read);
    return ()=>window.removeEventListener('popstate',read);
  },[pool,fields]);
  const vendors = new Set(state.vendor);
  function save(next) {
    const url=new URL(location.href);
    for(const key of ['model','vendor','age','weights',...fields.map(f=>f.key)]) {
      url.searchParams.delete(key);
      for(const v of [].concat(next[key] || [])) if(v && v!=='all') url.searchParams.append(key,v);
    }
    history.replaceState(history.state,'',url);
    setState(next);
  }
  const set = key=>value=>save({...state,[key]:value==='all' && key!=='model' ? undefined : value});
  const filtered=pool.filter(m=>
    (!vendors.size || vendors.has(m.family)) &&
    (!state.weights || state.weights===m.weights) &&
    inAgeBand(AGE_BANDS.find(b=>b.key===state.age) || AGE_BANDS[0],m.released) &&
    [m.name,m.family,m.provider,m.inference].join(' ').toLowerCase().includes((state.model||'').trim().toLowerCase()) &&
    fields.every(f=>!state[f.key] || f.read(m)===state[f.key]));
  const dropdown = f=><FilterDropdown key={f.key} label={f.label} grow={mobile} labelWidth={130}
    options={f.options} value={state[f.key]||'all'} onChange={set(f.key)}/>;
  const n=fields.slice(1).filter(f=>state[f.key]).length;
  const extra={
    primary:dropdown(fields[0]), count:n+Number(!!state.effort), reset:()=>save({}),
    toggle:<button className="more11" aria-expanded={expanded} onClick={()=>expand(!expanded)}>
      {expanded?'Свернуть':'Ещё фильтры'}{n ? ' · '+n:''} {expanded?'−':'+'}</button>,
    advanced:(mobile || expanded) && <div className="filters11">{fields.slice(1).map(dropdown)}</div>,
  };
  return {filtered,
    filters:<LeaderFilters extra={extra} models={pool} q={state.model||''} setQ={set('model')}
      vendors={vendors} setVendors={fn=>set('vendor')([...fn(vendors)])} price="all"
      age={state.age||'all'} setAge={set('age')} weights={state.weights||'all'} setWeights={set('weights')}
      shown={filtered.length} total={pool.length}/>};
}
