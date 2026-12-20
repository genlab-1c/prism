// Поддерживаем формы TOTAL из пакетов PRISM-1.1. Неизвестную форму нельзя считать нулём.
export function countBslTests(source) {
  const total = source.match(/;TOTAL=(\d+)/i);
  if (total) return Number(total[1]);
  const fixed = source.match(/Всего\s*=\s*(\d+)/i);
  if (fixed) return Number(fixed[1]);

  const list = source.match(/Номера\s*=\s*СтрРазделить\("([^"]+)",\s*","\)/i);
  if (list && /Строка\(Номера\.Количество\(\)\)/i.test(source)) return list[1].split(',').length;

  if (/Строка\(Случаи\.Количество\(\)\)/i.test(source)) {
    let count = 0;
    const repeats = [1];
    for (const line of source.split('\n')) {
      if (/^\s*Для\s/i.test(line)) {
        const bounds = line.match(/=\s*(\d+)\s+По\s+(\d+)\s+Цикл/i);
        repeats.push(bounds ? repeats.at(-1) * (Number(bounds[2]) - Number(bounds[1]) + 1) : NaN);
      }
      if (/^\s*КонецЦикла/i.test(line)) repeats.pop();
      if (/^\s*Случаи\.Добавить\(/i.test(line)) count += repeats.at(-1);
    }
    if (count > 0) return count;
  }
  throw Error('Не удалось определить число тест-кейсов BSL');
}
