import React from 'react';
import { Tag } from '../core/Tag.jsx';
import { Hint } from '../chrome/Hint.jsx';

const stickyLeft = (bg) => ({ position: 'sticky', left: 0, zIndex: 1, background: bg });
export const card = { background: 'var(--surface)', border: '1px solid var(--line)', borderRadius: 'var(--radius-lg)' };
export const colHead = (extra = {}) => ({ fontFamily: 'var(--font-mono)', fontSize: 11, fontWeight: 700, letterSpacing: '0.06em', textTransform: 'uppercase', color: 'var(--ink-400)', ...extra });

export function Segmented({ items, value, onChange, compact=false }) {
  return (
    <div style={{ display: 'inline-flex', gap: 2, padding: 3, background: 'var(--surface-sunken)', border: '1px solid var(--line)', borderRadius: 'var(--radius-md)' }}>
      {items.map((it) => {
        const on = it.key === value;
        const button = <button key={it.key} aria-pressed={on} onClick={() => onChange(it.key)} style={{ border: 'none', cursor: 'pointer', borderRadius: 'var(--radius-sm)', padding: compact ? '7px 9px' : '7px 15px', fontFamily: 'var(--font-mono)', fontSize: 12.5, fontWeight: on ? 600 : 500, background: on ? 'var(--surface-raised)' : 'transparent', color: on ? 'var(--ink-100)' : 'var(--ink-400)', transition: 'background var(--dur-fast) var(--ease)' }}>{it.label}</button>;
        return it.hint ? <Hint key={it.key} text={it.hint} style={{display:'inline-flex'}}>{button}</Hint> : button;
      })}
    </div>
  );
}

export const heat = (v,axis) => v == null
    ? { background: 'transparent', color: 'var(--ink-400)' }
    : { background: `color-mix(in srgb, var(--axis-${axis}) ${Math.round(10 + (v / 10) * 36)}%, transparent)`, color: v >= 4 ? 'var(--ink-100)' : 'var(--ink-300)' };

// Общая сетка профиля лидерборда и открытых попыток в карточке модели.
export function ProfileGrid({rows,cols,labels,axis,heading,rowLabel,cell,onRow,onCell}) {
  const grid = (onCell?'112px':'minmax(180px,1.4fr)')+' repeat('+cols.length+',minmax(64px,1fr))';
  return <div style={{...card,overflowX:'auto'}}>
    <div style={{display:'grid',gridTemplateColumns:grid,alignItems:'center',background:'var(--surface-sunken)',borderBottom:'1px solid var(--line)'}}>
      <span style={{...colHead(),padding:'12px 20px',...stickyLeft('var(--surface-sunken)'),zIndex:2}}>{heading}</span>
      {cols.map(c=><span key={c} style={{padding:'10px 6px',display:'grid',placeItems:'center'}}>
        <Tag color={axis}>{labels[c] || c}</Tag>
      </span>)}
    </div>
    {rows.map((row,i)=>{
      const top=!onCell && i===0;
      const background=top?'var(--top-tint)':'transparent';
      return <div key={row.id} onClick={onRow && (()=>onRow(row))}
        style={{display:'grid',gridTemplateColumns:grid,alignItems:'stretch',borderTop:'1px solid var(--line)',cursor:onRow?'pointer':'default',background}}
        onMouseEnter={e=>e.currentTarget.style.background='var(--hover-overlay)'}
        onMouseLeave={e=>e.currentTarget.style.background=background}>
        <div style={{padding:'10px 20px',...(onCell && {display:'grid',alignItems:'center'}),...stickyLeft(top?'var(--top-tint)':'var(--surface)')}}>{rowLabel(row)}</div>
        {cols.map(c=>{
          const {value,n,total,text,tip,ariaLabel,color}=cell(row,c) ?? {};
          const style={margin:5,borderRadius:'var(--radius-sm)',display:'grid',placeItems:'center',fontFamily:'var(--font-mono)',
            fontVariantNumeric:'tabular-nums',fontSize:14,fontWeight:600,...heat(value,axis)};
          const content=text ?? value?.toFixed(1) ?? '—';
          if (!onCell) return <span key={c} style={style}>{content}{total!=null && <small className="bank11-coverage"> {n}/{total}</small>}</span>;
          return <Hint key={c} text={tip} style={{display:'grid'}}>
            <button type="button" aria-label={ariaLabel} onClick={()=>onCell(row,c)}
              style={{...style,border:0,padding:0,minHeight:40,cursor:'pointer',...(color && {
                background:'color-mix(in srgb, '+color+' 32%, transparent)',color:'var(--ink-100)',fontSize:11,
              })}}>{content}</button>
          </Hint>;
        })}
      </div>;
    })}
  </div>;
}
