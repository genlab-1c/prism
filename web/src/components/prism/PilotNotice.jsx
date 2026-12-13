import React from 'react';
import { VendorLogo } from './VendorLogo.jsx';
import pilot from '../../data/pilot.json';
import '../../styles/edition-notice.css';
import '../../styles/pilot.css';

// Срез пилота на общей выборке. В клиент передаются только агрегаты.
const total = pilot.reduce((sum, model) => sum + model.attempts, 0);
const generationWord = { one: 'генерация', few: 'генерации', many: 'генераций' }[new Intl.PluralRules('ru').select(total)];
const tokens = pilot.reduce((sum, model) => sum + model.tokens, 0);
const formatTokens = new Intl.NumberFormat('ru-RU');
const axes = ['S', 'M', 'O', 'P', 'Q'];
const decimal = new Intl.NumberFormat('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const legend = ['Решено дважды', 'Решено один раз', 'Не решено'];
const percent = new Intl.NumberFormat('ru-RU', { style: 'percent', maximumFractionDigits: 1 });
const passed = model => model.tasks[0] * 2 + model.tasks[1];
const rate = model => percent.format(passed(model) / model.attempts);
const sampleSize = pilot[0].tasks.reduce((sum, n) => sum + n, 0);

function PilotRow({ model }) {
  const { name, vendor, tasks, attempts } = model;
  const info = legend.map((label, i) => label + ' — ' + tasks[i]).join(' · ');
  return (
    <div className="pilot-row">
      <span className="pilot-model"><VendorLogo vendor={vendor} name={name} size={23} />{name}</span>
      <span className="pilot-cells" role="img" aria-label={info}>
        {tasks.map((count, i) => Array.from({ length: count }, (_, n) =>
          <i className={'pilot-mark mark-' + i} key={i + '-' + n} />))}
      </span>
      <span className="pilot-rate num"><small>{passed(model)}/{attempts}</small><b>{rate(model)}</b></span>
    </div>
  );
}

export function PilotNotice() {
  const [expanded, setExpanded] = React.useState(false);
  return (
    <section className="edition-notice pilot" aria-labelledby="pilot-title">
      <div className="pilot-layout">
        <div>
          <div className="pilot-meta">PRISM-1.1 · ПИЛОТ <time dateTime="2026-12-13">13 декабря 2026</time></div>
          <h2 id="pilot-title">Первые результаты PRISM-1.1</h2>
          <p>26 задач · {pilot.length} моделей · {total}&nbsp;{generationWord} · {decimal.format(tokens / 1e6)}&nbsp;млн&nbsp;токенов</p>
          <p className="pilot-note">Все 26 задач прошли проверку. Банк пополняется. Процент показывает долю решений, прошедших все функциональные тесты.</p>
          <button type="button" aria-expanded={expanded} aria-controls="pilot-details" onClick={() => setExpanded(!expanded)}>
            {expanded ? 'Свернуть результаты' : 'Результаты SMOP и Q'}
            <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
              <path d="m4 6 4 4 4-4" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </button>
        </div>
        <div className="pilot-plot">
          <div className="pilot-heading"><span>1 ячейка = 1 задача</span><span>Прошли все тесты</span></div>
          {pilot.map(model => <PilotRow key={model.vendor} model={model} />)}
          <div className="pilot-legend">{legend.map((label, i) =>
            <span key={label}><i className={'pilot-mark mark-' + i} />{label}</span>)}</div>
        </div>
      </div>
      <div className="edition-notice__evidence" id="pilot-details" hidden={!expanded}>
        <div className="pilot-scroll" role="region" aria-label="Баллы пилота" tabIndex={0}>
          <table>
            <thead><tr><th scope="col">Модель</th><th scope="col">Токены</th>
              <th scope="col">Решено задач</th><th scope="col">Прошли все тесты</th>
              {axes.map(axis => <th scope="col" key={axis} style={{color: axis === 'Q' ? 'var(--ink-100)' : 'var(--axis-' + axis.toLowerCase() + ')'}}>{axis}</th>)}
            </tr></thead>
            <tbody>{pilot.map(model => <tr key={model.vendor}>
              <th scope="row">{model.name}</th><td>{formatTokens.format(model.tokens)}</td>
              <td>{model.tasks[0] + model.tasks[1]}/{sampleSize}</td>
              <td>{rate(model)}<small>{passed(model)}/{model.attempts}</small></td>
              {model.scores.map((value, i) => <td key={axes[i]}>
                {value == null ? '—' : decimal.format(value)}
                {model.coverage[i] < model.attempts && <small>{model.coverage[i]}/{model.attempts}</small>}
              </td>)}
            </tr>)}</tbody>
          </table>
        </div>
        <p className="pilot-note">Для сравнения взяли общую выборку из {sampleSize} задач. Задача считается решённой, если хотя бы одно решение прошло все тесты (M = 10). Ячейки в каждой строке сгруппированы по числу таких решений.</p>
        <p className="pilot-note">S — синтаксис, M — семантика, O — оптимальность, P — платформа. Под средним баллом указано покрытие, если ось измерена не для всех решений. Прочерк означает отсутствие замеров. Q — среднее итоговых оценок решений по шкале от 0 до 10.</p>
        <p className="pilot-note">В расход включены входные и выходные токены сохранённых решений и поиска метаданных. Повторные запросы учтены не полностью. Результаты предварительные.</p>
      </div>
    </section>
  );
}
