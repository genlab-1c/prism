// Показываем запрошенный режим. Объём токенов не определяет reasoning_effort.
export function reasoningSummary(values) {
  const known = values.filter(v => ['none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max'].includes(v));
  const levels = [...new Set(known)].sort();
  if (!levels.length) return { label: '', description: 'Уровень рассуждений не указан в данных прогона' };
  const partial = known.length !== values.length;
  const level = levels.length === 1 ? levels[0] : 'разные';
  return {
    label: level + (partial ? '*' : ''),
    detail: levels.join(', ') + (partial ? ' · ' + known.length + ' из ' + values.length + ' попыток' : ''),
    description: 'Запрошенный уровень рассуждений · ' + levels.join(', ') +
      (partial ? ' · указан в ' + known.length + ' из ' + values.length + ' попыток' : ''),
  };
}
