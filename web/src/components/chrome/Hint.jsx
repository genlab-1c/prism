import React from 'react';

// кастомный тултип в родной палитре (приподнятая поверхность, обычный текст, тонкая рамка),
// следует за курсором — не дефолтный белый и без инверсии цветов.
export function Tooltip({ x, y, text }) {
  // Длинную подсказку переносим по словам и не даём уехать за правый край окна: в одну
  // строку она обрезалась ровно на середине фразы.
  const wide = String(text).length > 46;
  const w = wide ? 300 : 0;
  const vw = typeof window === 'undefined' ? 1200 : window.innerWidth;
  const left = wide ? Math.max(8, Math.min(x + 14, vw - w - 12)) : x + 14;
  return (
    <span role="tooltip" style={{ position: 'fixed', left, top: y + 16, zIndex: 60, pointerEvents: 'none',
      background: 'var(--surface-raised)', color: 'var(--ink-200)', border: '1px solid var(--line)',
      borderRadius: 'var(--radius-sm)', padding: '6px 10px', fontFamily: 'var(--font-mono)', fontSize: 11.5,
      lineHeight: 1.45, maxWidth: wide ? w : undefined, whiteSpace: wide ? 'normal' : 'nowrap',
      boxShadow: '0 6px 18px rgba(0,0,0,0.22)' }}>{text}</span>
  );
}
// тот же тултип, но на произвольном элементе: наведение на само число, а не на всю строку
export function Hint({ text, children, style, focusable = false }) {
  const [pos, setPos] = React.useState(null);
  return (
    <span style={{ ...style, cursor: 'help' }}
      tabIndex={focusable ? 0 : undefined} aria-label={focusable ? text : undefined}
      role={focusable ? 'group' : undefined}
      onFocus={e => {
        const rect = e.currentTarget.getBoundingClientRect();
        setPos({ x: rect.left, y: rect.bottom });
      }}
      onBlur={() => setPos(null)}
      onKeyDown={e => { if (e.key === 'Escape') setPos(null); }}
      onMouseEnter={e => setPos({ x: e.clientX, y: e.clientY })}
      onMouseMove={(e) => setPos({ x: e.clientX, y: e.clientY })}
      onMouseLeave={() => setPos(null)}>
      {children}
      {pos && <Tooltip x={pos.x} y={pos.y} text={text} />}
    </span>
  );
}
