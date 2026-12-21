import React from 'react';
import { createPortal } from 'react-dom';
import { VendorLogo } from './VendorLogo.jsx';

const num = n => n == null ? '—' : Math.round(n).toLocaleString('ru-RU');
const date = iso => iso ? iso.slice(0,10).split('-').reverse().join('.') : '—';

export function ModelPreview({model, children}) {
  const [open, setOpen] = React.useState(false);
  const anchor = React.useRef(null);
  const box = React.useRef(null);
  const timer = React.useRef(null);
  const id = React.useId();
  const close = () => {
    clearTimeout(timer.current);
    setOpen(false);
  };
  React.useEffect(() => () => clearTimeout(timer.current), []);
  React.useLayoutEffect(() => {
    if (!open) return;
    const el = box.current;
    const rect = anchor.current.getBoundingClientRect();
    const x = Math.min(rect.right + 14, window.innerWidth - el.offsetWidth - 12);
    const y = Math.min(rect.top + (rect.height - el.offsetHeight)/2, window.innerHeight - el.offsetHeight - 12);
    el.style.left = Math.max(12,x) + 'px';
    el.style.top = Math.max(12,y) + 'px';
    const outside = e => {
      if (!el.contains(e.target) && !anchor.current?.contains(e.target)) close();
    };
    const scroll = e => {
      // Прокрутка к кнопке может завершиться уже после открытия превью.
      const current = anchor.current?.getBoundingClientRect();
      if (current?.top !== rect.top || current?.left !== rect.left) outside(e);
    };
    const escape = e => { if (e.key === 'Escape') close(); };
    document.addEventListener('keydown', escape);
    document.addEventListener('pointerdown', outside);
    window.addEventListener('resize', close);
    window.addEventListener('scroll', scroll, true);
    return () => {
      document.removeEventListener('keydown', escape);
      document.removeEventListener('pointerdown', outside);
      window.removeEventListener('resize', close);
      window.removeEventListener('scroll', scroll, true);
    };
  }, [open]);
  const leave = e => {
    clearTimeout(timer.current);
    if (e.pointerType === 'mouse') timer.current=setTimeout(close,180);
  };
  return <>
    <button type="button" className="lb-preview-anchor" ref={anchor}
      aria-expanded={open} aria-describedby={open ? id : undefined}
      onFocus={e => { if (e.currentTarget.matches(':focus-visible')) setOpen(true); }}
      onBlur={e => { if (!box.current?.contains(e.relatedTarget)) close(); }}
      onClick={e => {
        clearTimeout(timer.current);
        setOpen(true);
        if (e.detail === 0) requestAnimationFrame(() => box.current?.querySelector('a')?.focus());
      }}
      onPointerEnter={e => { if (e.pointerType === 'mouse') timer.current = setTimeout(() => setOpen(true),230); }}
      onPointerLeave={leave}>
      {children}
    </button>
    {open && createPortal(<aside ref={box} id={id} role="group" aria-label={model.name} className="lb-preview" onPointerEnter={()=>clearTimeout(timer.current)} onPointerLeave={leave} onBlur={close}>
      <Preview model={model}/>
      {model.slug && <a className="lb-details" href={import.meta.env.BASE_URL+'inspector/?model='+encodeURIComponent(model.id)}>Открыть в инспекторе</a>}
    </aside>,document.body)}
  </>;
}

function Preview({model:m}) {
  const {successes, search_tokens:search, code_tokens:code, temperature, max_tokens:limit} = m.preview;
  const weights = {open:'Открытые веса', proprietary:'Закрытые веса'}[m.weights];
  const fields = [
    ['Провайдер',m.provider],['Инференс',m.inference],
    ['Рассуждения (запрос)',m.effort ?? 'не указаны'],['Квантование',m.quantization || 'нет данных'],
    ['Температура',temperature?.toLocaleString('ru-RU')],['Лимит ответа',num(limit)],
  ];
  return <>
    <header>
      <VendorLogo vendor={m.vendor} name={m.name} size={34}/>
      <div><strong>{m.name}</strong><small>{[m.family,weights].filter(Boolean).join(' · ')}</small></div>
      <b>Q {m.qOverall.toFixed(2)}</b>
    </header>
    <dl>{fields.map(([name,value]) => <div key={name}><dt>{name}</dt><dd>{value ?? '—'}</dd></div>)}</dl>
    {m.requestedQuantization && <small>Запрошено квантование {m.requestedQuantization}</small>}
    {m.advertisedQuantization && <small>В каталоге на {m.catalogDate} · {m.advertisedQuantization.toUpperCase()}</small>}
    {successes && <section>
      <div className="lb-preview-line">Решено хотя бы раз <b>{successes[0]+successes[1]} из {m.attempts/2} задач</b></div>
      <div className="lb-preview-meter" aria-hidden="true">
        {successes.map((n,i)=>Array.from({length:n},(_,j)=><i key={i+'-'+j} data-result={i}/>))}
      </div>
      <div className="lb-preview-legend">{['Оба раза','Один раз','Ни разу'].map((text,i)=>
        <span key={i}><i data-result={i}/>{text} <b>{successes[i]}</b></span>)}</div>
    </section>}
    {m.tokens != null && <section>
      <div className="lb-preview-line">Токенов на испытание <b>{num(m.tokens/m.attempts)}</b></div>
      {search != null && code != null && <>
        {m.tokens > 0 && <div className="lb-token-bar" aria-hidden="true"><i style={{width:100*search/m.tokens+'%'}}/></div>}
        {['Поиск метаданных','Генерация решения'].map((label,i)=>
          <div className="lb-preview-line" key={label}><span><i data-result={i+3}/>{label}</span><b>{num([search,code][i]/m.attempts)}</b></div>)}
      </>}
      <div className="lb-preview-line">Всего за эксперимент <b>{num(m.tokens)}</b></div>
    </section>}
    <footer><small>Выпуск модели {date(m.released)}</small><small>Прогон {date(m.preview.date)}</small></footer>
  </>;
}
