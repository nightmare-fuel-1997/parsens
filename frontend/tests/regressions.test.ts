import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { setPendingStaffAuth, peekPendingStaffAuth, clearPendingStaffAuth } from '../src/auth/pendingStaffAuth.ts';
import {
  isAlertActive,
  isCriticalOrEmergency,
  isMuteCurrentlyActive,
  isOfflineAlert,
  isPendingInstallStatus,
  isVelocityAlert,
  normalizeWsTelemetry,
} from '../src/lib/slotStatus.ts';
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

test('normalizeWsTelemetry normalizes live ts and err into TelemetryPoint', () => {
  const pt = normalizeWsTelemetry(
    {
      ts: 1763980000,
      metrics: { temp: 24.5, humidity: 48.2 },
      err: ['pressure'],
      unit_id: 'PS-UNIT-1',
    },
    undefined,
    '42',
  );
  assert.ok(pt !== null);
  assert.equal(pt.slot_id, '42');
  assert.equal(pt.unit_id, 'PS-UNIT-1');
  assert.deepEqual(pt.metrics, { temp: 24.5, humidity: 48.2 });
  assert.deepEqual(pt.sensor_errors, ['pressure']);
  assert.equal(pt.server_received_ts, new Date(1763980000 * 1000).toISOString());
  assert.ok(pt.jalali_ts.length > 0);
  assert.equal(normalizeWsTelemetry({ bad: true }, undefined, '42'), null);
});

test('slotStatus alert and status helpers cover canonical Django & alias values', () => {
  assert.equal(isVelocityAlert('VELOCITY_SPIKE'), true);
  assert.equal(isVelocityAlert('ROC_SPIKE'), true);
  assert.equal(isVelocityAlert('THRESHOLD_HIGH'), false);

  assert.equal(isOfflineAlert('DEVICE_OFFLINE'), true);
  assert.equal(isOfflineAlert('LOS_OFFLINE'), true);
  assert.equal(isOfflineAlert('SENSOR_FAULT'), false);

  assert.equal(isCriticalOrEmergency('CRITICAL'), true);
  assert.equal(isCriticalOrEmergency('EMERGENCY'), true);
  assert.equal(isCriticalOrEmergency('WARNING'), false);

  assert.equal(isPendingInstallStatus('PENDING'), true);
  assert.equal(isPendingInstallStatus('PENDING_REVIEW'), true);
  assert.equal(isPendingInstallStatus('PROVISIONED'), false);
});

test('AlertsPage declares all React hooks before its early loading return', () => {
  const alertsPage = fs.readFileSync(path.join(SRC, 'pages', 'AlertsPage.tsx'), 'utf8');
  const loadingIdx = alertsPage.indexOf('if (loading)');
  assert.ok(loadingIdx > 0);
  const afterLoading = alertsPage.slice(loadingIdx);
  assert.equal(/\buse(State|Effect|Callback|Memo|Ref)\s*\(/.test(afterLoading), false);
});
