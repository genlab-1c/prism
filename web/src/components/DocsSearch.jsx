import React, { useEffect, useMemo, useRef, useState } from 'react';
import { SearchField } from './chrome/SearchField.jsx';
import '../styles/docs-search.css';

const normalize = text => text.toLowerCase().replaceAll('ё', 'е');
function Highlight({ text, terms }) {
  const normalized = normalize(text);
  const parts = [];
  let from = 0;
  while (from < text.length) {
    let next = -1;
    let length = 0;
    for (const term of terms) {
      const at = normalized.indexOf(term, from);
      if (at >= 0 && (next < 0 || at < next)) {
        next = at;
        length = term.length;
      }
    }
    if (next < 0) break;
    parts.push(text.slice(from, next), <mark key={next}>{text.slice(next, next + length)}</mark>);
    from = next + length;
  }
  return <>{parts}{text.slice(from)}</>;
}

function find(index, query, terms) {
  const hits = [];
  for (const row of index) {
    const { title, heading, text } = row;
    const label = normalize(title);
    const section = normalize(heading);
    const body = normalize(text);
    if (!terms.every(t => label.includes(t) || section.includes(t) || body.includes(t))) continue;
    const score = (section === query || (!heading && label === query)) ? 100 :
      section.includes(query) ? 80 : !heading && label.includes(query) ? 70 :
      body.includes(query) ? 50 : terms.filter(t => section.includes(t)).length * 5;
    const pos = body.includes(query) ? body.indexOf(query) : Math.max(0, body.indexOf(terms[0]));
    const start = Math.max(0, pos - 45);
    const snippet = (start ? '…' : '') + text.slice(start, start + 165) + (text.length > start + 165 ? '…' : '');
    hits.push({ ...row, score, snippet });
  }
  return hits.sort((a, b) => b.score - a.score).slice(0, 12);
}

export default function DocsSearch({ compact = false }) {
  const [query, setQuery] = useState('');
  const [index, setIndex] = useState(null);
  const [error, setError] = useState(false);
  const [open, setOpen] = useState(false);
  const [selected, setSelected] = useState(0);
  const input = useRef(null);
  const list = useRef(null);
  const value = normalize(query.trim());
  const terms = value.split(/\s+/).filter(Boolean);
  const hits = useMemo(() => index && value ? find(index, value, terms) : [], [index, value]);
  const show = Boolean(open && value);
  useEffect(() => {
    function shortcut(e) {
      if ((e.ctrlKey || e.metaKey) && e.code === 'KeyK') {
        e.preventDefault();
        input.current.focus();
        input.current.select();
        setOpen(true);
      }
    }
    document.addEventListener('keydown', shortcut);
    return () => document.removeEventListener('keydown', shortcut);
  }, []);
  useEffect(() => {
    if (!open || index) return;
    const controller = new AbortController();
    setError(false);
    fetch(import.meta.env.BASE_URL + 'docs/search.json', { signal: controller.signal })
      .then(res => { if (!res.ok) throw Error(); return res.json(); })
      .then(setIndex)
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [open, index]);
  useEffect(() => {
    if (show) list.current?.children[selected]?.scrollIntoView({ block: 'nearest' });
  }, [selected, show]);
  function keydown(e) {
    if (e.key === 'Escape') {
      e.preventDefault();
      setOpen(false);
      setQuery('');
    } else if (show && hits.length) {
      if (e.key === 'Enter') {
        e.preventDefault();
        location.assign(hits[selected].href);
        setOpen(false);
      } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        setSelected((selected + (e.key === 'ArrowDown' ? 1 : -1) + hits.length) % hits.length);
      }
    }
  }
  return <div className={'docs-search' + (compact ? ' compact' : '')}
    onBlur={e => { if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false); }}>
    <SearchField ref={input} label="Поиск по документации" placeholder={compact ? 'Поиск' : 'Поиск по документации, командам и терминам'}
      role="combobox" aria-expanded={show} aria-controls={show ? 'doc-hits' : undefined}
      aria-activedescendant={show && hits.length ? 'doc-hit-' + selected : undefined}
      autoComplete="off" maxLength={140} value={query} onFocus={() => setOpen(true)}
      onKeyDown={keydown} onChange={e => { setSelected(0); setQuery(e.target.value); setOpen(true); }}>
      {!query && <kbd>Ctrl K</kbd>}
    </SearchField>
    {show && <div className="docs-hits" id="doc-hits" ref={list} role="listbox" aria-label="Результаты поиска">
      {hits.length ? hits.map(({ href, title, group, heading, snippet }, i) =>
        <a key={href} id={'doc-hit-' + i} href={href} role="option" aria-selected={i === selected}
          onClick={() => setOpen(false)}>
          <small>{group} / <Highlight text={title} terms={terms} /></small>
          {heading && <strong><Highlight text={heading} terms={terms} /></strong>}
          {snippet && <span><Highlight text={snippet} terms={terms} /></span>}
        </a>) : <p role="status">{error ? 'Не удалось загрузить поиск. Попробуйте ещё раз.' : index ? 'Ничего не найдено. Попробуйте другое слово.' : 'Ищем…'}</p>}
    </div>}
  </div>;
}
