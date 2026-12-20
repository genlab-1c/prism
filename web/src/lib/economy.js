import { fmtRubFine } from './insights.js';

export const METRICS = {
  cost: { key: 'genCost', label: 'цена одной генерации', log: true, fmt: fmtRubFine, better: 'дешевле' },
  time: { key: 'avgTime', label: 'среднее время на задачу', log: false, fmt: (v) => `${v}с`, better: 'быстрее' },
  tokens: { key: 'tokPerGen', label: 'токенов на генерацию', log: true, fmt: (v) => (v >= 1000 ? `${(v / 1000).toFixed(1)}к` : `${Math.round(v)}`), better: 'экономнее' },
};

// Парето-оптимальные: никто не лучше И по качеству, И по метрике (меньше = лучше)
export function paretoSet(pts) {
  const set = new Set();
  for (const p of pts) {
    const dominated = pts.some((o) => o.id !== p.id && o.x <= p.x && o.q >= p.q && (o.x < p.x || o.q > p.q));
    if (!dominated) set.add(p.id);
  }
  return set;
}
