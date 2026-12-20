import React from 'react';
import { Hint } from '../chrome/Hint.jsx';

export const tips = {
  rank: 'Место по итоговому Q сохраняется при фильтрации и сортировке.',
  model: 'В скобках указан запрошенный уровень рассуждений. Ниже — разработчик, провайдер и исполнитель запросов.',
  solved: 'Доля испытаний, в которых пройдены все функциональные тесты (M = 10).',
  accepted: 'Доля испытаний с M = 10, P = 10 и O ≥ 6. Для задач без профиля нагрузки требование к O снимается.',
  S: 'Синтаксис. Корректность кода и прохождение проверки синтаксиса.',
  M: 'Семантика. Насколько решение соответствует условию задачи по результатам функциональных тестов.',
  O: 'Оптимальность. Эффективность решения по результатам нагрузочных измерений.',
  P: 'Платформа. Корректность работы с платформой и метаданными 1С.',
  spread: 'Средняя абсолютная разница Q между двумя испытаниями одной задачи. Учитываются только пары с двумя оценками. Чем меньше, тем стабильнее результат.',
  coverage: 'Охват SMOP — доля измеренных осей среди всех применимых во всех испытаниях.',
  qOverall: 'Итоговый балл Q. Сначала усредняются два испытания задачи, затем все задачи с равными весами. Отказ или лимит без решения даёт нулевой вклад.',
};
const percent = v => v == null ? '—' : v.toLocaleString('ru-RU', {style:'percent', maximumFractionDigits:1});
const score = v => v == null ? '—' : v.toFixed(2);
const ratio = (key, label, count, total = 'attempts') => ({
  key, label, width:'78px',
  exportCell: m => [percent(m[key]), m[total] ? m[count] + '/' + m[total] : ''],
  render(m) {
    const [value, note] = this.exportCell(m);
    return <><b>{value}</b><small className="bank11-coverage">{note}</small></>;
  },
});

export function columns11(ScoreCell) {
  return [
    ratio('solved', 'Решено', 'passed'),
    ratio('accepted', 'Принято', 'acceptedCount'),
    ...[...'SMOP'].map(axis => ({
      key:axis, label:axis, width:'46px',
      exportCell:m => [score(m[axis])],
      render:m => m[axis] == null
        ? <Hint focusable text={axis === 'O' ? 'Нет результатов нагрузочных измерений для расчёта O.' : 'Нет измерений для расчёта среднего балла по этой оси.'}>—</Hint>
        : <ScoreCell v={m[axis]} axis={axis} precision={2}/>,
    })),
    {key:'spread', label:'ΔQ', width:'60px',
      exportCell:m => [score(m.spread)],
      render:m => m.spread == null ? <Hint focusable text="Нет пар испытаний с двумя измеренными оценками Q.">—</Hint>
        : <><b>{score(m.spread)}</b><small className="bank11-coverage">{m.pairs} {['пар','пара','пары'][plural(m.pairs)]}</small></>},
    ratio('coverage', 'Охват', 'axesDone', 'axesTotal'),
  ];
}
function plural(n) {
  if (n % 100 >= 11 && n % 100 <= 14) return 0;
  return n % 10 === 1 ? 1 : n % 10 >= 2 && n % 10 <= 4 ? 2 : 0;
}
