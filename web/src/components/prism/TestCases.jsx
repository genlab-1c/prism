import React from 'react';

/* ---------- вьюер тестов категории A (вход → ожидание) ---------- */
function MiniTable({ columns = [], rows = [] }) {
  return (
    <table style={{ borderCollapse: 'collapse', fontFamily: 'var(--font-mono)', fontSize: 11.5 }}>
      <thead><tr>{columns.map((c) => <th key={c} style={{ textAlign: 'left', padding: '3px 9px', color: 'var(--ink-400)', borderBottom: '1px solid var(--line)', fontWeight: 600 }}>{c}</th>)}</tr></thead>
      <tbody>{rows.map((r, i) => <tr key={i}>{r.map((cell, j) => <td key={j} style={{ padding: '3px 9px', color: 'var(--ink-200)', borderBottom: '1px solid var(--line-soft)' }}>{String(cell)}</td>)}</tr>)}</tbody>
    </table>
  );
}
function Val({ v }) {
  if (v && typeof v === 'object' && v.__table__) return <MiniTable columns={v.__table__.columns} rows={v.__table__.rows} />;
  return <span style={{ fontFamily: 'var(--font-mono)', fontSize: 12, color: 'var(--ink-200)' }}>{typeof v === 'string' ? `"${v}"` : JSON.stringify(v)}</span>;
}
// Тест — одной строкой: статус · номер · аргументы → ожидание. Упавшие (из diag.failedIdx) подсвечены.
export function TestCases({ cases = [], failed = [], passed = null, total = null }) {
  const fset = new Set(failed);
  const allPass = passed != null && total != null && passed === total;
  // «pass» уверенно, если failedIdx покрывает ВСЕ провалы (прошло + упало = всего) — тогда остальные точно зелёные
  const reliable = passed != null && total != null && (allPass || passed + failed.length === total);
  const mark = (i) => (fset.has(i) ? 'fail' : reliable ? 'pass' : null);
  const COL = { fail: 'var(--danger)', pass: 'var(--axis-o)' };
  return (
    <div style={{ padding: 12, display: 'flex', flexDirection: 'column', gap: 6 }}>
      {passed != null && total != null && (
        <div style={{ fontFamily: 'var(--font-mono)', fontSize: 11.5, color: 'var(--ink-400)', padding: '0 4px 4px' }}>
          прошло <b style={{ color: allPass ? 'var(--axis-o)' : 'var(--ink-200)' }}>{passed}/{total}</b>
          {failed.length ? <> · упал на тестах <b style={{ color: 'var(--danger)' }}>{failed.map((i) => i + 1).join(', ')}</b></> : null}
        </div>
      )}
      {cases.map((c, i) => {
        const st = mark(i);
        const col = st ? COL[st] : 'var(--ink-400)';
        return (
          <div key={i} style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap', padding: '9px 12px', borderRadius: 'var(--radius-sm)', border: '1px solid var(--line)', background: st === 'fail' ? 'var(--danger-soft)' : 'var(--surface-sunken)' }}>
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 7, minWidth: 62, flex: 'none' }}>
              {st && <span style={{ width: 8, height: 8, borderRadius: '50%', background: col }} />}
              <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11.5, fontWeight: 600, color: st ? col : 'var(--ink-300)' }}>тест {i + 1}</span>
            </span>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', minWidth: 0, flex: 1 }}>
              {(c.args || []).map((a, j) => <Val key={j} v={a} />)}
              <span style={{ color: 'var(--axis-o)', fontFamily: 'var(--font-mono)', fontSize: 13 }}>→</span>
              <Val v={c.expected} />
            </div>
            {st && <span style={{ marginLeft: 'auto', fontFamily: 'var(--font-mono)', fontSize: 11, fontWeight: 600, color: col }}>{st === 'fail' ? 'не прошёл' : 'пройден'}</span>}
          </div>
        );
      })}
    </div>
  );
}
