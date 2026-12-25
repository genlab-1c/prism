// Границы интервалов применяются к исходным показателям до округления.
const group = (key,label,read,options) => ({key,label,read,options});
const band = (key,label,read,limit,unit) => group(key,label,m=>{
  const n=read(m);
  return n==null ? null : n<limit ? 'low':'high';
}, [['low','< '+limit+unit],['high','≥ '+limit+unit]]);

export const slices = [
  group('effort','рассуждения',m=>m.effort),
  group('provider','провайдер',m=>m.provider),
  group('inference','инференс',m=>m.inference),
  group('quant','квантование API',m=>m.quantization),
  group('route','маршрут',m=>m.metrics?.status,[['verified','подтверждён'],['direct','прямой API']]),
  band('time','медиана',m=>m.metrics?.seconds,60,' с'),
  band('tokens','токены за попытку',m=>m.tokens==null ? null : m.tokens/m.attempts,20000,''),
  band('coverage','охват',m=>m.coverage==null ? null : m.coverage*100,75,'%'),
  band('limit','лимит ответа',m=>m.metrics ? m.metrics.limits*100/m.attempts:null,10,'%'),
  band('solved','решено',m=>m.solved*100,25,'%'),
  band('accepted','принято',m=>m.accepted*100,25,'%'),
];

export function fieldsFor(models) {
  return slices.map(({key,label,read,options})=>({
    key,label,read:m=>read(m)||'нет данных',
    options:[{key:'all',label:'все'},...(options ?? [...new Set(models.map(m=>read(m)||'нет данных'))].sort().map(v=>[v,v]))
      .map(([key,label])=>({key,label}))],
  }));
}
