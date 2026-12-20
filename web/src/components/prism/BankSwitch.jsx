import React from 'react';
import '../../styles/bank-switch.css';

const descriptions = {
  '1.0': 'Алгоритмы и базовые задачи на платформе 1С',
  '1.1': 'Прикладные задачи, где нужно сочетать несколько механизмов 1С',
};
export function BankSwitch({ releases, active, select }) {
  const selected = active ? '1.1' : '1.0';
  return (
    <nav className="bank-switch" aria-labelledby="bank-switch-heading">
      <h2 id="bank-switch-heading">Выпуски банка задач</h2>
      <div className="bank-line" role="group" aria-label="Ветка 1. Атомарные задачи">
        <span className="bank-name"><small>Ветка 1</small>Атомарные задачи</span>
        <div className="bank-options">
          {releases.map(({ id, version, status, open, closed }) => (
            <div className="bank-option" key={id}>
              <button type="button" aria-pressed={selected === version}
                onClick={() => select(version === '1.1')}>
                <span className="bank-title">
                  PRISM-{version} ({id.split('-').at(-1)})
                  <small>
                    {({ fixed:'Завершён', draft:'Подготовка', collecting:'Активен', open:'Открыт' })[status]}
                  </small>
                </span>
                <span>{descriptions[version]}</span>
                <span className="bank-counts">
                  <b>{open + closed} задач</b>
                  <span>{open} открытых</span>
                  <span>{closed} закрытых</span>
                </span>
              </button>
              <a className="bank-passport" href={`${import.meta.env.BASE_URL}docs/${id}/`}
                aria-label={`Паспорт банка PRISM-${version}`}>Паспорт →</a>
            </div>
          ))}
        </div>
      </div>
      <div className="bank-line bank-line-project">
        <span className="bank-name"><small>Ветка 2</small>В разработке</span>
        <div className="bank-upcoming">
          <span className="bank-title">PRISM-2.0</span>
          <span>Новый формат задач для разработки на 1С</span>
        </div>
      </div>
    </nav>
  );
}
