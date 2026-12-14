import React from 'react';

import { categories, topics, works } from '../data/research-library';
import { Icon } from './chrome/Chrome.jsx';
import { FilterDropdown } from './chrome/FilterDropdown.jsx';
import '../styles/research.css';

const normalize = (text) => text.toLocaleLowerCase('ru').replaceAll('ё', 'е');
const entries = [...works]
  .sort((a, b) => (b.date ?? '').localeCompare(a.date ?? ''))
  .map((work) => ({
    ...work,
    searchText: normalize([
      work.title, work.author, work.supervisor, work.publisher, categories[work.category], work.description, work.relation,
      ...work.topics.map((topic) => topics[topic]),
    ].join(' ')),
  }));

const sourceOptions = [
  { key: '', label: 'все материалы' },
  { key: 'prism', label: 'Материалы PRISM' },
  { key: 'external', label: 'Внешние материалы' },
];
const categoryOptions = [
  { key: '', label: 'все типы' },
  ...Object.entries(categories).map(([key, label]) => ({ key, label })),
];
const topicOptions = [
  { key: '', label: 'все темы' },
  ...Object.entries(topics).map(([key, label]) => ({ key, label })),
];
const orderOptions = [
  { key: 'newest', label: 'сначала новые' },
  { key: 'oldest', label: 'сначала ранние' },
];
const dayFormat = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'short', timeZone: 'UTC' });
const monthFormat = new Intl.DateTimeFormat('ru-RU', { month: 'long', year: 'numeric', timeZone: 'UTC' });

function Work({ work, Heading, selectedTopic, onTopicChange }) {
  const format = work.date?.length === 10 ? dayFormat : monthFormat;
  const date = work.date && format.format(new Date(work.date));
  return (
    <li data-work>
      <article className="research-work">
        <div className="research-work-meta">
          <span>{categories[work.category]}{work.source === 'prism' && ' · Материал PRISM'}</span>
          {work.date && <time dateTime={work.date}>{date}</time>}
        </div>
        <Heading className="research-work-title"><a href={work.url}>{work.title}<span aria-hidden="true" className="research-external">↗</span></a></Heading>
        <p className="research-work-byline">
          {work.supervisor ? (
            <><strong>Автор:</strong> {work.author}<br />
              <strong>Научный руководитель:</strong> {work.supervisor}<br />
              {work.publisher}</>
          ) : <>{work.author} · {work.publisher}</>}
        </p>
        {work.description.split('\n\n').map((paragraph) => <p key={paragraph}>{paragraph}</p>)}
        <ul className="research-topics" role="list" aria-label="Темы">
          {work.topics.map((topic) => <li key={topic}>
            <button type="button" aria-pressed={selectedTopic === topic}
              onClick={() => onTopicChange(selectedTopic === topic ? '' : topic)}>{topics[topic]}</button>
          </li>)}
        </ul>
        {work.relation && <p className="research-relation"><strong>Связь с PRISM.</strong> {work.relation}</p>}
        {work.links?.length > 0 && (
          <ul className="research-related" role="list" aria-label="Связанные ссылки">
            {work.links.map((link) => <li key={link.url}><a href={link.url}>{link.title}</a></li>)}
          </ul>
        )}
      </article>
    </li>
  );
}

export function ResearchLibrary({ embedded = false }) {
  const [query, setQuery] = React.useState('');
  const [source, setSource] = React.useState('');
  const [category, setCategory] = React.useState('');
  const [topic, setTopic] = React.useState('');
  const [order, setOrder] = React.useState('newest');
  const search = React.useRef(null);
  const WorkHeading = embedded ? 'h3' : 'h2';

  const terms = normalize(query).trim().split(/\s+/).filter(Boolean);
  const matching = entries.filter((work) => (
    (!source || work.source === source)
    && (!category || work.category === category)
    && (!topic || work.topics.includes(topic))
    && terms.every((term) => work.searchText.includes(term))
  ));
  if (order === 'oldest') {
    matching.sort((a, b) => {
      if (!a.date || !b.date) return Number(!a.date) - Number(!b.date);
      return a.date.localeCompare(b.date);
    });
  }

  const reset = () => {
    setQuery('');
    setSource('');
    setCategory('');
    setTopic('');
    search.current?.focus();
  };

  return (
    <>
      <div className="research-filters" role="group" aria-label="Поиск и фильтры исследований">
        <label className="research-search">
          <Icon name="search" size={13} aria-hidden="true" />
          <input ref={search} type="search" aria-label="Поиск по библиотеке" placeholder="название, тема или автор…" value={query} onChange={(event) => setQuery(event.target.value)} />
        </label>
        <div className="research-filter-grid">
          <FilterDropdown grow labelWidth={0} label="происхождение" value={source} onChange={setSource} options={sourceOptions} />
          <FilterDropdown grow labelWidth={32} label="тип" value={category} onChange={setCategory} options={categoryOptions} />
          <FilterDropdown grow labelWidth={32} label="тема" value={topic} onChange={setTopic} options={topicOptions} />
          <FilterDropdown grow labelWidth={32} label="дата" value={order} onChange={setOrder} options={orderOptions} />
        </div>
        <div className="research-results">
          <span role="status">Показано {matching.length} из {entries.length}</span>
          {(query || source || category || topic) && <button type="button" onClick={reset}>сбросить фильтры</button>}
        </div>
      </div>

      {matching.length ? (
        <ul className="research-work-list" role="list" aria-label="Результаты поиска по библиотеке">
          {matching.map((work) => <Work key={work.url} work={work} Heading={WorkHeading} selectedTopic={topic} onTopicChange={setTopic} />)}
        </ul>
      ) : (
        <p className="research-empty">По этим условиям ничего не найдено.</p>
      )}
    </>
  );
}
