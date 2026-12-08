import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { setPendingStaffAuth, peekPendingStaffAuth, clearPendingStaffAuth } from '../src/auth/pendingStaffAuth.ts';
import { isAlertActive, isMuteCurrentlyActive } from '../src/lib/slotStatus.ts';
import { sanitizeCsvCell } from '../src/lib/csv.ts';

const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', 'src');

test('isAlertActive recognizes Django ACTIVE_TIER_* and excludes ACKNOWLEDGED/RESOLVED', () => {
  assert.equal(isAlertActive('ACTIVE_TIER_1'), true);
  assert.equal(isAlertActive('ACTIVE_TIER_2'), true);
  assert.equal(isAlertActive('ACTIVE_TIER_3'), true);
  assert.equal(isAlertActive('ACKNOWLEDGED'), false);
  assert.equal(isAlertActive('RESOLVED'), false);
});

test('isMuteCurrentlyActive checks start and end bounds accurately', () => {
  const now = Date.now();
  assert.equal(
    isMuteCurrentlyActive({
      id: 1,
      group_id: null,
      slot_id: 1,
      starts_at: new Date(now - 60_000).toISOString(),
      ends_at: new Date(now + 60_000).toISOString(),
      reason: 'check',
    }),
    true,
  );
  assert.equal(
    isMuteCurrentlyActive({
      id: 2,
      group_id: null,
      slot_id: 1,
      starts_at: new Date(now + 60_000).toISOString(),
      ends_at: new Date(now + 120_000).toISOString(),
      reason: 'future',
    }),
    false,
  );
});

test('pendingStaffAuth stores secret strictly in memory and clears cleanly', () => {
  setPendingStaffAuth({ identifier: 'staff@parsense.ir', secret: 'Secret!1', enrolled: false });
  assert.equal(peekPendingStaffAuth()?.identifier, 'staff@parsense.ir');
  assert.equal(peekPendingStaffAuth()?.enrolled, false);
  clearPendingStaffAuth();
  assert.equal(peekPendingStaffAuth(), null);
});

test('LoginPage uses setPendingStaffAuth instead of passing secret in router state', () => {
  const login = fs.readFileSync(path.join(SRC, 'pages', 'LoginPage.tsx'), 'utf8');
  assert.equal(login.includes('setPendingStaffAuth'), true);
  assert.match(login, /navigate\('\/staff\/login',\s*\{\s*replace:\s*true,\s*state:\s*\{\s*from\s*\},\s*\}\)/);
});

test('Export requests use export_format= and ISO start= query params', () => {
  const reports = fs.readFileSync(path.join(SRC, 'pages', 'ReportsPage.tsx'), 'utf8');
  const slotDetail = fs.readFileSync(path.join(SRC, 'pages', 'SlotDetailPage.tsx'), 'utf8');
  const alerts = fs.readFileSync(path.join(SRC, 'pages', 'AlertsPage.tsx'), 'utf8');
  assert.match(reports, /telemetry\/export\/\?export_format=/);
  assert.equal(reports.includes('&range=${preset}'), false);
  assert.match(slotDetail, /telemetry\/export\/\?export_format=csv&start=/);
  assert.match(alerts, /alerts\/export\/\?export_format=csv/);
});

test('sanitizeCsvCell prevents formula injection and escapes quotes cleanly', () => {
  assert.equal(sanitizeCsvCell('=cmd|calc'), "'=cmd|calc");
  assert.equal(sanitizeCsvCell('  +SUM(A1:A2)'), "'  +SUM(A1:A2)");
  assert.equal(sanitizeCsvCell('-10+2'), "'-10+2");
  assert.equal(sanitizeCsvCell('@HYPERLINK("x")'), `"'@HYPERLINK(""x"")"`);
  assert.equal(sanitizeCsvCell('سالن "شمال", ۱'), `"سالن ""شمال"", ۱"`);
  assert.equal(sanitizeCsvCell('۲۴.۵'), '۲۴.۵');
});
