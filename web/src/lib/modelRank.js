// Харнесс присваивает место до округления Q. Для старых снимков остаётся сортировка по баллу.
export function compareRank(a, b, category) {
  const x = category ? a[category] : a;
  const y = category ? b[category] : b;
  if (x?.rank != null && y?.rank != null) return x.rank - y.rank;
  const key = category ? 'q' + category : 'qOverall';
  return (b[key] ?? -1) - (a[key] ?? -1);
}
