export const outcomes = {
  compile:'Ошибка компиляции', runtime:'Ошибка выполнения', wrong:'Неверный ответ',
  token_limit:'Лимит ответа', refused:'Отказ модели', solved:'Решено',
};
export const stability = {both:'Решено дважды', once:'Решено один раз', neither:'Не решено ни разу'};
export const filters = {all:'Все задачи',...stability,spread:'По разбросу Q',...outcomes};

// Фильтруем задачи, но открываем именно ту попытку, которая соответствует исходу.
export function matchIndex(task, filter) {
  if (Object.hasOwn(outcomes,filter)) return task.runs.findIndex(r=>r.outcome===filter);
  if (Object.hasOwn(stability,filter)) {
    const solved = task.runs.filter(r=>r.scores.M===10).length;
    if (solved!=={both:2,once:1,neither:0}[filter]) return -1;
    if (filter==='once') return task.runs.findIndex(r=>r.scores.M===10);
  }
  return 0;
}

export function filteredTasks(tasks,filter) {
  const list = tasks.filter(t=>matchIndex(t,filter)>=0);
  if (filter==='spread') list.sort((a,b)=>(b.stats.spread ?? -1)-(a.stats.spread ?? -1));
  return list;
}
