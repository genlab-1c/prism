import React from 'react';
import { useIsMobile } from '../../lib/useMediaQuery.js';

/* ---------- вьюер метаданных синтетической базы 1С — дерево как в Конфигураторе ---------- */
const KIND_LABEL = {
  catalogs: 'Справочники', documents: 'Документы', accumulation_registers: 'Регистры накопления',
  information_registers: 'Регистры сведений', accounting_registers: 'Регистры бухгалтерии',
  charts_of_accounts: 'Планы счетов', charts_of_characteristic_types: 'Планы видов характеристик', chart_of_characteristic_types: 'Планы видов характеристик',
  enums: 'Перечисления', constants: 'Константы',
};
const kindPrefix = {
  catalogs: 'Справочник', documents: 'Документ', accumulation_registers: 'РегистрНакопления',
  information_registers: 'РегистрСведений', accounting_registers: 'РегистрБухгалтерии',
  charts_of_accounts: 'ПланСчетов', chart_of_characteristic_types: 'ПланВидовХарактеристик', charts_of_characteristic_types:'ПланВидовХарактеристик',
  constants: 'Константа', enums: 'Перечисление',
};
const GROUP_LABEL = { dimensions: 'Измерения', resources: 'Ресурсы', attributes: 'Реквизиты' };
const fmtType = (v) => {
  if (v == null) return '';
  if (typeof v !== 'object') return String(v);
  let s = v.type || '';
  if (v.length != null) s += `(${v.length}${v.precision != null ? `,${v.precision}` : ''})`;
  return s || JSON.stringify(v);
};

// одна строка дерева: треугольник (если есть потомки) + имя + бэйджи + тип; сворачивается по клику
function TreeNode({ depth = 0, name, nameColor, badges = [], type, defaultOpen = true, children }) {
  const isMobile = useIsMobile();
  const kids = React.Children.toArray(children).filter(Boolean);
  const has = kids.length > 0;
  const [open, setOpen] = React.useState(defaultOpen);
  const [hover, setHover] = React.useState(false);
  return (
    <div>
      <div onClick={has ? () => setOpen((o) => !o) : undefined}
        onMouseEnter={() => setHover(true)} onMouseLeave={() => setHover(false)}
        style={{ display: 'flex', alignItems: 'center', gap: 7, minHeight: 24, borderRadius: 'var(--radius-xs)', width: 'max-content', minWidth: '100%',
          padding: '2px 8px', paddingLeft: 8 + depth * (isMobile ? 13 : 18), cursor: has ? 'pointer' : 'default',
          background: hover ? 'var(--hover-overlay)' : 'transparent', fontFamily: 'var(--font-mono)', fontSize: 12.5 }}>
        <span style={{ width: 10, flex: 'none', textAlign: 'center', fontSize: 9, color: 'var(--ink-400)',
          transform: open ? 'rotate(90deg)' : 'none', transition: 'transform var(--dur-fast) var(--ease)', visibility: has ? 'visible' : 'hidden' }}>▶</span>
        <span style={{ color: nameColor || 'var(--ink-200)', fontWeight: nameColor ? 600 : 500, whiteSpace: 'nowrap' }}>{name}</span>
        {badges.map((b) => <span key={b} style={{ fontSize: 10, color: 'var(--axis-p)', background: 'var(--axis-p-soft)', borderRadius: 'var(--radius-xs)', padding: '1px 6px' }}>{b}</span>)}
        {type && <span style={{ color: 'var(--ink-400)', marginLeft: 2 }}>{type}</span>}
      </div>
      {open && has && <div>{kids}</div>}
    </div>
  );
}

// объект конфигурации: бэйджи (иерархия/тип регистра/периодичность) + группы полей + табличные части
function ObjectNode({ depth, name, def = {}, loaded }) {
  const badges = loaded ? ['в контексте'] : [];
  const extra = loaded == null ? [] : [
    ['Владельцы', def.owners], ['Движения по регистрам бухгалтерии', def.accounting_registers],
    ['План счетов', def.chart_of_accounts], ['Типы значений', def.value_types],
    ['Виды субконто', def.ext_dimension_types], ['Максимум субконто', def.max_ext_dimension_count],
    ['Корреспонденция', def.correspondence == null ? null : def.correspondence ? 'Да' : 'Нет'],
  ].filter(([,v]) => v != null);
  if (def.hierarchical) badges.push('иерархия');
  if (def.register_type) badges.push(def.register_type === 'Balance' ? 'остатки' : def.register_type === 'Turnovers' ? 'обороты' : String(def.register_type));
  if (def.periodicity) badges.push(`период: ${def.periodicity}`);
  const groups = ['dimensions', 'resources', 'attributes'].filter((g) => def[g] && Object.keys(def[g]).length);
  const ts = def.tabular_sections || {};
  return (
    <TreeNode depth={depth} name={name} nameColor={loaded === false ? 'var(--ink-200)' : 'var(--axis-p)'} badges={badges}
      defaultOpen={loaded ?? true} type={loaded != null && def.type ? fmtType(def) : undefined}>
      {extra.map(([key,v]) => <TreeNode key={key} depth={depth + 1} name={key} type={Array.isArray(v) ? v.join(', ') : String(v)} />)}
      {Array.isArray(def.registers) && def.registers.length > 0 &&
        <TreeNode depth={depth + 1} name="движения" type={`→ ${def.registers.join(', ')}`} />}
      {groups.map((g) => (
        <TreeNode key={g} depth={depth + 1} name={GROUP_LABEL[g]} nameColor="var(--ink-300)">
          {Object.entries(def[g]).map(([k, v]) => <TreeNode key={k} depth={depth + 2} name={k} type={fmtType(v)} />)}
        </TreeNode>
      ))}
      {Object.entries(ts).map(([tname, tdef]) => (
        <TreeNode key={tname} depth={depth + 1} name={tname} nameColor="var(--axis-p)" badges={['таб. часть']}>
          {Object.entries(tdef.attributes || {}).map(([k, v]) => <TreeNode key={k} depth={depth + 2} name={k} type={fmtType(v)} />)}
        </TreeNode>
      ))}
    </TreeNode>
  );
}

export function ConfigView({ config, loaded, only }) {
  const isMobile = useIsMobile();
  const known = Object.keys(KIND_LABEL);
  const keys = [...known.filter((k) => config[k]), ...Object.keys(config).filter((k) => !known.includes(k) && config[k] && typeof config[k] === 'object')];
  return (
    <div style={{ padding: isMobile ? '10px 4px' : '12px 8px', overflowX: 'auto' }}>
      {keys.map((k) => {
        const objs = config[k];
        if (!objs || typeof objs !== 'object' || !Object.keys(objs).length) return null;
        const entries=Object.entries(objs).filter(([name])=>!only || kindPrefix[k]+'.'+name===only);
        if (!entries.length) return null;
        return (
          <TreeNode key={k} depth={0} name={KIND_LABEL[k] || k} nameColor="var(--ink-100)">
            {entries.map(([name, def]) => <ObjectNode key={name} depth={1} name={name} def={def || {}}
              loaded={loaded?.includes(`${kindPrefix[k]}.${name}`)} />)}
          </TreeNode>
        );
      })}
    </div>
  );
}
