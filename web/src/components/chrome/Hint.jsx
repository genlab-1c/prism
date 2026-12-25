import React from 'react';

// кастомный тултип в родной палитре (приподнятая поверхность, обычный текст, тонкая рамка),
// следует за курсором — не дефолтный белый и без инверсии цветов.
export function Tooltip({ x, y, text, id }) {
  const ref = React.useRef(null);
  React.useLayoutEffect(() => {
    const node = ref.current;
    const {width,height} = node.getBoundingClientRect();
    node.style.left = Math.max(8, Math.min(x+14, window.innerWidth-width-10)) + 'px';
    node.style.top = Math.max(8, y+height+24 > window.innerHeight ? y-height-12 : y+16) + 'px';
  }, [x,y,text]);
  return (
    <span ref={ref} id={id} role="tooltip" style={{ position: 'fixed', left:0, top:0, zIndex: 60, pointerEvents: 'none',
      background: 'var(--surface-raised)', color: 'var(--ink-200)', border: '1px solid var(--line)',
      borderRadius: 'var(--radius-sm)', padding: '6px 10px', fontFamily: 'var(--font-mono)', fontSize: 11.5,
      lineHeight: 1.45, width:'max-content', maxWidth:'min(300px, calc(100vw - 24px))', whiteSpace:'normal',
      textAlign:'left', fontWeight:400, textTransform:'none', letterSpacing:'normal', overflowWrap:'anywhere',
      boxShadow: '0 6px 18px rgba(0,0,0,0.22)' }}>{text}</span>
  );
}
// тот же тултип, но на произвольном элементе: наведение на само число, а не на всю строку
export function Hint({ text, children, style, focusable = false }) {
  const id = React.useId();
  const [pos, setPos] = React.useState(null);
  return (
    <span style={{ ...style, cursor: 'help' }}
      tabIndex={focusable ? 0 : undefined} aria-describedby={pos ? id : undefined}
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
      {pos && <Tooltip id={id} x={pos.x} y={pos.y} text={text} />}
    </span>
  );
}
