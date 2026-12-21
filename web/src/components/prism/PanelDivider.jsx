import React from 'react';

// Сохраняем пропорции, а ограничения в пикселях задаёт сетка для текущего окна.
const storageKey = 'prism.inspector.layout.v1';
export function usePanelLayout() {
  const [sizes,setSizes] = React.useState({});
  React.useEffect(()=>{
    try {
      const saved=JSON.parse(localStorage.getItem(storageKey));
      if (saved && typeof saved==='object') setSizes(saved);
    } catch { /* Хранилище браузера может быть отключено. */ }
  },[]);
  const style={};
  for (const key of ['tasks','compare','editor','second','context','prompt']) {
    const n=sizes[key];
    if (Number.isFinite(n)) style['--ix-'+key]=n+'%';
  }
  function save(key,value) {
    const next=key ? {...sizes,[key]:value} : {};
    setSizes(next);
    try { localStorage.setItem(storageKey,JSON.stringify(next)); } catch { /* Только в текущем окне. */ }
  }
  return {style,save};
}

export function PanelDivider({name,label,rows=false,save}) {
  const drag=React.useRef(null);
  const ref=React.useRef(null);
  const axis=rows?'height':'width';
  const position=rows?'clientY':'clientX';
  const variable='--ix-'+name;
  function measure(el) {
    const parent=el.parentElement;
    const rect=parent.getBoundingClientRect();
    const length=rect[axis];
    const start=rows?'top':'left';
    const pixels=el.getBoundingClientRect()[start]-rect[start];
    return {parent,length,pixels};
  }
  React.useEffect(()=>{
    const el=ref.current;
    const observer=new ResizeObserver(()=>{
      if (!el.isConnected) return;
      const {pixels,length}=measure(el);
      if (length) el.setAttribute('aria-valuenow',Math.round(100*pixels/length));
    });
    observer.observe(el.parentElement);
    observer.observe(el.previousElementSibling);
    return ()=>observer.disconnect();
  },[axis]);
  function move(e) {
    const d=drag.current;
    if (!d || d.id!==e.pointerId) return;
    const percent=(d.pixels+e[position]-d.start)*100/d.length;
    d.parent.style.setProperty(variable,percent+'%');
  }
  function finish(e) {
    const d=drag.current;
    if (!d || d.id!==e.pointerId) return;
    const {pixels,length}=measure(e.currentTarget);
    d.parent.style.removeProperty(variable);
    drag.current=null;
    if (e.type!=='pointercancel' && length) save(name,pixels*100/length);
  }
  function keydown(e) {
    const keys=rows?['ArrowUp','ArrowDown']:['ArrowLeft','ArrowRight'];
    if (e.key==='Enter') {save(name,undefined);return;}
    if (!keys.includes(e.key)) return;
    e.preventDefault();
    const {pixels,length}=measure(e.currentTarget);
    save(name,Math.max(0,Math.min(100,(pixels+(e.key===keys[0]?-24:24))*100/length)));
  }
  return <div ref={ref} className={'ix-divider ix-'+name+'-divider'}
    role="separator" aria-label={label} aria-orientation={rows?'horizontal':'vertical'}
    tabIndex={0} title={label+' · Перетащите границу. Двойной щелчок — исходный размер.'}
    onKeyDown={keydown} onDoubleClick={()=>save(name,undefined)}
    onPointerDown={e=>{
      if (e.button!==0 || !e.isPrimary) return;
      e.currentTarget.setPointerCapture(e.pointerId);
      drag.current={...measure(e.currentTarget),id:e.pointerId,start:e[position]};
    }} onPointerMove={move} onPointerUp={finish} onPointerCancel={finish} onLostPointerCapture={finish}/>;
}
