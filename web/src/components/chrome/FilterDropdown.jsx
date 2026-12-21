import React from 'react';

// выпадашка фильтра в идиоме проекта (как MobileTaskPicker/MobileComparePicker в ModelDetail):
// триггер выглядит как select, открытый список стилизован в палитре — нативный оверлей не в теме.
// grow — мобильный вариант: контрол на всю строку, подписи фиксированной ширины (одна вертикаль)
export function FilterDropdown({ label, value, onChange, options, grow, labelWidth = 48, ariaLabel }) {
  const [open, setOpen] = React.useState(false);
  const trigger = React.useRef(null);
  const close = () => {
    setOpen(false);
    trigger.current?.focus();
  };
  const cur = options.find((o) => o.key === value) || options[0];
  const isDefault = value === options[0].key;
  const rowStyle = (active) => ({ width: '100%', display: 'flex', alignItems: 'center', padding: '8px 11px', cursor: 'pointer', border: 'none', textAlign: 'left', whiteSpace: 'normal', fontFamily: 'var(--font-mono)', fontSize: 12, color: active ? 'var(--ink-100)' : 'var(--ink-300)', background: active ? 'var(--surface-raised)' : 'transparent', borderLeft: `2px solid ${active ? 'var(--brand)' : 'transparent'}` });
  return (
    <div
      onKeyDown={(event) => {
        if (event.key === 'Escape' && open) {
          event.stopPropagation();
          close();
        }
      }}
      style={{ position: 'relative', minWidth: 0, width: grow ? '100%' : undefined }}
    >
      <button ref={trigger} type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open}
        title={cur.label} aria-label={ariaLabel ? ariaLabel + ' · ' + cur.label : undefined}
        style={{ width: grow ? '100%' : undefined, display: 'flex', alignItems: 'center', gap: 8, height: grow ? 32 : 30, padding: '0 10px', cursor: 'pointer', textAlign: 'left',
          background: 'var(--surface-sunken)', border: `1px solid ${open ? 'var(--brand)' : 'var(--line)'}`, borderRadius: 'var(--radius-sm)',
          fontFamily: 'var(--font-mono)', fontSize: 11.5, color: 'var(--ink-400)' }}>
        {label && <span style={{ flex: 'none', minWidth: grow ? labelWidth : undefined, whiteSpace: 'nowrap' }}>{label}</span>}
        <span style={{ flex: grow ? 1 : 'none', minWidth: 0, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', fontSize: 12, color: isDefault ? 'var(--ink-200)' : 'var(--ink-100)', fontWeight: isDefault ? 400 : 600 }}>{cur.label}</span>
        <span aria-hidden="true" style={{ flex: 'none', fontSize: 10, transform: open ? 'rotate(180deg)' : 'none', transition: 'transform var(--dur-fast) var(--ease)' }}>▾</span>
      </button>
      {open && (
        <>
          <div onClick={() => setOpen(false)} style={{ position: 'fixed', inset: 0, zIndex: 19 }} />
          <div style={{ position: 'absolute', top: 'calc(100% + 4px)', left: 0, zIndex: 20, minWidth: '100%', width: grow ? '100%' : 'max-content', maxHeight: 300, overflowY: 'auto',
            background: 'var(--surface)', border: '1px solid var(--line)', borderRadius: 'var(--radius-lg)', boxShadow: '0 12px 32px rgba(0,0,0,0.4)' }}>
            {options.map((o) => (
              <button type="button" key={o.key} disabled={o.disabled} aria-pressed={o.key === value} onClick={() => { onChange(o.key); close(); }} style={{...rowStyle(o.key === value),overflowWrap:"anywhere",...(o.disabled ? {opacity:0.45,cursor:"default"} : {})}}>{o.label}</button>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
