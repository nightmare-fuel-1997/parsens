import assert from 'node:assert/strict';
import test from 'node:test';
import {
  formatJalaliClock,
  hasMetric,
  hasSensorError,
  idKey,
  isSlotFault,
  isSlotOffline,
  isSlotOnline,
  isSlotPending,
  isSlotSuspended,
  sameId,
  sortTelemetryChronological,
} from '../src/lib/slotStatus.ts';

test('sameId and idKey normalize numeric Django IDs and string mock IDs', () => {
  assert.equal(sameId(4, '4'), true);
  assert.equal(sameId('slot-1', 'slot-1'), true);
  assert.equal(sameId(4, 5), false);
  assert.equal(sameId(null, 'null'), false);
  assert.equal(idKey(42), '42');
  assert.equal(idKey(undefined), '');
});

test('slot status predicates handle both Django and mock enums', () => {
  assert.equal(isSlotOnline('PROVISIONED'), true);
  assert.equal(isSlotOnline('INSTALLED_ACTIVE'), true);
  assert.equal(isSlotOnline('SENSOR_FAULT'), true);
  assert.equal(isSlotOnline('OFFLINE_LOS'), false);

  assert.equal(isSlotPending('PENDING_INSTALLATION'), true);
  assert.equal(isSlotPending('PENDING_INSTALL'), true);
  assert.equal(isSlotOffline('OFFLINE_LOS'), true);
  assert.equal(isSlotOffline('DECOMMISSIONED'), true);
  assert.equal(isSlotFault('SENSOR_FAULT'), true);
  assert.equal(isSlotSuspended('SUSPENDED'), true);
});

test('hasSensorError and hasMetric safely tolerate missing/null arrays', () => {
  assert.equal(hasSensorError(undefined, 'temp'), false);
  assert.equal(hasSensorError({ sensor_errors: null }, 'temp'), false);
  assert.equal(hasSensorError({ sensor_errors: ['temp'] }, 'temp'), true);

  assert.equal(hasMetric(undefined, 'pressure'), false);
  assert.equal(hasMetric({ supported_metrics: null }, 'pressure'), false);
  assert.equal(hasMetric({ supported_metrics: ['temp', 'pressure'] }, 'pressure'), true);
});

test('formatJalaliClock extracts HH:MM from YYYY/MM/DD HH:MM:SS and HH:MM', () => {
  assert.equal(formatJalaliClock('1405/09/06 14:17:46'), '14:17');
  assert.equal(formatJalaliClock('1405/09/06 09:05'), '09:05');
  assert.equal(formatJalaliClock(null), '—');
});

test('sortTelemetryChronological sorts newest-first Django points ascending', () => {
  const input = [
    { server_received_ts: '2026-11-27T10:47:46Z', val: 3 },
    { server_received_ts: '2026-11-27T09:47:46Z', val: 1 },
    { server_received_ts: '2026-11-27T10:17:46Z', val: 2 },
  ];
  const out = sortTelemetryChronological(input);
  assert.deepEqual(
    out.map((p) => p.val),
    [1, 2, 3],
  );
  assert.equal(input[0].val, 3);
});
