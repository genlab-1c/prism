import test from 'node:test';
import assert from 'node:assert/strict';
import { reasoningSummary } from './reasoning.mjs';

test('Режим без рассуждений отличается от отсутствующих сведений', () => {
  assert.equal(reasoningSummary(['', null, undefined]).label, '');
  assert.equal(reasoningSummary(['none']).label, 'none');
  assert.equal(reasoningSummary(['high', 'high']).label, 'high');
});
test('Разные и неполные настройки видны в сводке', () => {
  assert.equal(reasoningSummary(['medium', 'high']).label, 'разные');
  const partial = reasoningSummary(['medium', null]);
  assert.equal(partial.label, 'medium*');
  assert.equal(partial.detail, 'medium · 1 из 2 попыток');
  assert.match(partial.description, /1 из 2/);
});
