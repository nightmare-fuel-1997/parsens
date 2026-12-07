import assert from 'node:assert/strict';
import test from 'node:test';
import { faNum, formatValue, jalaliDate, mmss, relativeFa, toLatinDigits } from '../src/lib/format.ts';

test('formatValue keeps negative numbers and fixed decimals in Latin digits', () => {
  assert.equal(formatValue(-18, 1), '-18.0');
  assert.equal(formatValue(26.84, 1), '26.8');
  assert.equal(formatValue(1013.2, 1), '1,013.2');
});

test('faNum formats descriptive counts with Persian digits without thousands separators', () => {
  assert.equal(faNum(0), '۰');
  assert.equal(faNum(12), '۱۲');
  assert.equal(faNum(2026), '۲۰۲۶');
});

test('toLatinDigits normalizes Persian and Arabic-Indic numerals', () => {
  assert.equal(toLatinDigits('۱۲۳۴۵۶'), '123456');
  assert.equal(toLatinDigits('٠٩١٢٣٤'), '091234');
  assert.equal(toLatinDigits('۵ دقیقه پیش'), '5 دقیقه پیش');
});

test('mmss formats and clamps negative countdown seconds', () => {
  assert.equal(mmss(522), '08:42');
  assert.equal(mmss(65), '01:05');
  assert.equal(mmss(-10), '00:00');
});

test('relativeFa formats recent timestamps cleanly in Persian', () => {
  const now = Date.parse('2026-11-27T10:00:00Z');
  assert.equal(relativeFa(now - 12_000, now), '۱۲ ثانیه پیش');
  assert.equal(relativeFa(now - 180_000, now), '۳ دقیقه پیش');
  assert.equal(relativeFa('not-a-date', now), '—');
});

test('jalaliDate renders Asia/Tehran Persian calendar date', () => {
  const out = jalaliDate.format(Date.parse('2026-11-27T08:00:00Z'));
  assert.match(out, /۱۴۰۵/);
});
